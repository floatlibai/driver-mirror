"""Independent vendor HAL + PyTorch consumer. Use all but the configured headroom."""
import torch, torch_npu, os, time
torch.npu.set_device(int(os.getenv("BORROW_DEVICE","0")))
torch.manual_seed(12)
w=torch.nn.Parameter(torch.randn(256,256,device='npu'))
x=torch.ones(512,256,device='npu')
opt=torch.optim.SGD([w],lr=0.1)
def step():
    opt.zero_grad(set_to_none=True)
    loss=(x@w).square().mean()
    loss.backward()
    opt.step()
    return loss.item()
a=step()
free,total=torch.npu.mem_get_info()
size=256<<20
count=(free-(1024<<20))//size
assert 0<count<256
chunks=[]
for i in range(count):
    chunks.append(torch.full((size,),i%239,dtype=torch.uint8,device='npu'))
torch.npu.synchronize()
if os.getenv("LOAN_GROUP"):
    from pathlib import Path
    root=Path(os.environ['LOAN_GROUP'])
    width=int(os.environ['LOAN_WIDTH'])
    (root/('loan-ready-'+os.environ['BORROW_DEVICE'])).touch(exist_ok=False)
    deadline=time.monotonic()+90
    while len(list(root.glob('loan-ready-*')))<width:
        if time.monotonic()>deadline:
            raise TimeoutError("other training ranks")
        time.sleep(.1)
b=step()
assert 0<=b<a
print('LOAN',os.getpid(),free>>20,len(chunks)*256,torch.npu.mem_get_info()[0]>>20,a,b,flush=True)
for i,t in enumerate(chunks):
    assert (t.cpu()==i%239).all().item()
print('LOAN_VERIFIED',len(chunks)*256,flush=True)
