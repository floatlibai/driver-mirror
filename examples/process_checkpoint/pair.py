"""One process per die. Keep Gloo throughout and rebuild HCCL on wake."""

import ctypes as c
import datetime
import gc
import hashlib
import os
import subprocess
import sys
import time
from pathlib import Path

import card

import torch
import torch.distributed as dist
import torch.multiprocessing as mp
import torch_npu


def worker(rank, out, rounds, offset):
    from contextlib import redirect_stdout

    with (
        open(out / f"rank{rank}.log", "x", buffering=1) as stream,
        redirect_stdout(stream),
    ):
        run_worker(rank, out, rounds, offset)


def run_worker(rank, out, rounds, offset):
    device = rank + offset
    identity = (os.getpid(), Path("/proc/self/stat").read_text().split()[21])

    def sample(tag):
        assert identity == (
            os.getpid(),
            Path("/proc/self/stat").read_text().split()[21],
        )
        print(
            "sample",
            tag,
            identity,
            time.time(),
            next(
                x
                for x in Path("/proc/self/status").read_text().splitlines()
                if "VmRSS:" in x
            ),
        )
        if rank == 0:
            raw = subprocess.check_output(["npu-smi", "info"], text=True)
            (out / (tag + ".txt")).write_text(raw)
            return card.usage(raw)

    timeout = datetime.timedelta(seconds=70)
    dist.init_process_group(
        "gloo",
        init_method=(out / "store").as_uri(),
        rank=rank,
        world_size=2,
        timeout=timeout,
    )
    for i in range(3):
        idle = sample("idle" + str(i))
    dist.barrier()
    torch.npu.set_device(device)
    lib = c.CDLL("./libcheckpoint.so")
    lib.ckpt_backup.argtypes = lib.ckpt_restore.argtypes = [c.c_uint64]

    def check(f, *args):
        t = time.monotonic()
        rc = f(*args)
        print(f.__name__, rc, time.monotonic() - t)
        if rc:
            raise RuntimeError((f.__name__, rc))

    check(lib.ckpt_start, device)
    alloc = torch.npu.memory.NPUPluggableAllocator(
        os.path.abspath("libcheckpoint.so"), "ckpt_alloc", "ckpt_free"
    )
    pool = torch.npu.memory.MemPool(alloc._allocator)
    host = torch.randint(1, 255, (32 << 20,), dtype=torch.uint8)
    integrated = os.getenv("INTEGRATED") == "1"
    if integrated:
        from vllm_ascend.device_allocator.camem import CaMemAllocator

        manager = CaMemAllocator.get_instance()
        data = host.npu()
        with manager.use_memory_pool("weights"):
            weight = torch.arange(4096, dtype=torch.float32).npu()
        with manager.use_memory_pool("kv_cache"):
            kv = torch.ones_like(weight)
        tensor_ptrs = (weight.data_ptr(), kv.data_ptr())
        lib.ckpt_covers.argtypes = [c.c_void_p, c.c_size_t]

        def replay(i, pg):
            assert tensor_ptrs == (weight.data_ptr(), kv.data_ptr())
            kv.fill_(i + 1)
            expected = torch.arange(4096, dtype=torch.float32) * 3 + i + 1
            stream = torch.npu.Stream()
            stream.wait_stream(torch.npu.current_stream())
            with torch.npu.stream(stream):
                tmp = weight * 3 + kv
            torch.npu.current_stream().wait_stream(stream)
            assert torch.equal(tmp.cpu(), expected)
            graph = torch.npu.NPUGraph()
            with torch.npu.graph(graph, stream=stream):
                result = weight * 3 + kv
                if os.getenv("GRAPH_HCCL"):
                    dist.all_reduce(result, group=pg)
            if os.getenv("GRAPH_HCCL"):
                expected *= 2
            graph.replay()
            torch.npu.synchronize()
            assert torch.equal(result.cpu(), expected)
            graph.reset()
            print("GRAPH PASS", i)

    else:
        with torch.npu.memory.use_mem_pool(pool):
            data = host.npu()
    addr = data.data_ptr()

    def communicate(i):
        print("new HCCL", i)
        pg = dist.new_group(backend="hccl", timeout=timeout)
        x = torch.full((1024,), float(rank + i + 1), device=f"npu:{device}")
        dist.all_reduce(x, group=pg)
        assert (x.cpu() == 2 * i + 3).all()
        torch.npu.synchronize()
        print("HCCL PASS", i)
        return pg

    pg = communicate(0)
    if integrated:
        replay(0, pg)
    for i in range(rounds):
        host[0] = 1 + i
        data.copy_(host)
        digest = hashlib.sha256(host.numpy()).hexdigest()
        assert digest == hashlib.sha256(data.cpu().numpy()).hexdigest()
        print("before", hex(addr), digest)
        sample("active" + str(i))
        dist.barrier()
        dist.destroy_process_group(pg)
        del pg
        if integrated:
            manager.sleep(("weights",))
            for item in manager.pointer_to_data.values():
                assert item.is_asleep
                if item.cpu_backup_tensor is not None:
                    manager._release_cpu_backup(item.cpu_backup_tensor)
        gc.collect()
        torch.npu.synchronize()
        torch.npu.empty_cache()
        print(
            "segments",
            [(hex(r["address"]), r["total_size"]) for r in torch.npu.memory_snapshot()],
        )
        dist.barrier()
        if integrated:
            for seg in torch.npu.memory_snapshot():
                if seg["address"] not in manager.pointer_to_data:
                    assert lib.ckpt_covers(seg["address"], seg["total_size"]), seg
        if os.getenv("FAIL_RANK"):
            from rank_gate import GroupFailure, coordinated

            try:
                coordinated(
                    lib, dist.group.WORLD, "backup", 0 if rank == 1 else 256 << 20
                )
            except GroupFailure as e:
                print("backup vote", e)
                assert lib.ckpt_state_get() == 0
            else:
                raise AssertionError("lost backup failure")
            coordinated(lib, dist.group.WORLD, "backup", 256 << 20)
        else:
            check(lib.ckpt_backup, 256 << 20)
        dist.barrier()
        check(lib.ckpt_release)
        dist.barrier()
        start = time.monotonic()
        for t in (0, 3, 10):
            if t:
                time.sleep(max(0, start + t - time.monotonic()))
            cur = sample(f"sleep{i}-{t}")
            if rank == 0:
                print(
                    "delta",
                    card.delta(idle, cur, offset),
                )
        dist.barrier()
        if os.getenv("FAIL_RANK"):
            try:
                coordinated(
                    lib, dist.group.WORLD, "restore", 0 if rank == 1 else 256 << 20
                )
            except GroupFailure as e:
                print("restore vote", e)
                assert lib.ckpt_state_get() == 2
            else:
                raise AssertionError("lost restore failure")
            coordinated(lib, dist.group.WORLD, "restore", 256 << 20)
            print("GROUP RETRY PASS", i)
        else:
            check(lib.ckpt_restore, 256 << 20)
        torch_npu._C._recovery_all_npu_stream(device)
        check(lib.ckpt_unlock)
        assert (
            data.data_ptr() == addr
            and digest == hashlib.sha256(data.cpu().numpy()).hexdigest()
        )
        print("after", hex(addr), digest)
        dist.barrier()
        if integrated:
            manager.wake_up(["weights"])
            assert torch.equal(weight.cpu(), torch.arange(4096, dtype=torch.float32))
            manager.wake_up(["kv_cache"])
        pg = communicate(i + 1)
        if integrated:
            replay(i + 1, pg)
        sample("awake" + str(i))
    dist.destroy_process_group(pg)
    if integrated:
        del kv, weight
        gc.collect()
        manager.release_pools()
    del pg, data, pool, alloc
    gc.collect()
    torch.npu.empty_cache()
    dist.destroy_process_group()
    print("PAIR PASS")


if __name__ == "__main__":
    out = Path(sys.argv[1]).resolve()
    out.mkdir()
    mp.spawn(worker, args=(out, int(sys.argv[2]), int(sys.argv[3])), nprocs=2)
