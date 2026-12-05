#!/usr/bin/env python3
"""Train the CNN+LSTM decoder.
   python train.py --data "data/*.npz" --out runs/model.pt
   python train.py --synth 12 --out runs/synth.pt        # toolchain smoke test only
"""
import argparse, os
import numpy as np
import torch
import torch.nn.functional as F
from emgband import config as C, dataset, synth
from emgband.model import GestureNet


def chunks(recs, seq, stride):
    X, Y = [], []
    for f, l in recs:
        for s in range(0, len(f) - seq + 1, stride):
            X.append(f[s:s + seq]); Y.append(l[s:s + seq])
    return torch.tensor(np.stack(X)), torch.tensor(np.stack(Y))


def augment(x):
    """Per-channel gain drift (electrode contact) and +-1 pod rotation (donning error)."""
    B, T, _ = x.shape
    v = x.view(B, T, C.NB, C.NPER, C.NCH).clone()
    v[:, :, :, 0, :] += 0.25 * torch.randn(B, 1, 1, C.NCH)
    out = torch.empty_like(v)
    for i, k in enumerate(np.random.randint(-1, 2, size=B)):
        out[i] = torch.roll(v[i], int(k), dims=-1)
    return out.view(B, T, -1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=None, help='glob of recordings, e.g. "data/*.npz"')
    ap.add_argument("--synth", type=int, default=0, help="use N synthetic recordings instead")
    ap.add_argument("--init", default=None, help="checkpoint to fine-tune from")
    ap.add_argument("--epochs", type=int, default=40)
    ap.add_argument("--seq", type=int, default=150)
    ap.add_argument("--bs", type=int, default=32)
    ap.add_argument("--lr", type=float, default=1e-3)
    ap.add_argument("--out", default="runs/model.pt")
    a = ap.parse_args()
    torch.manual_seed(0); np.random.seed(0)

    if a.synth:
        recs = [dataset.featurise(*synth.make_recording(60, seed=s))[:2] for s in range(a.synth)]
    else:
        recs = dataset.load_dir(a.data)
    assert len(recs) >= 2, "need at least two recordings (one is held out for validation)"
    n_val = max(1, len(recs) // 5)
    tr, va = recs[:-n_val], recs[-n_val:]
    allf = np.concatenate([f for f, _ in tr])
    mean, std = allf.mean(0), allf.std(0) + 1e-3
    norm = lambda rs: [((f - mean) / std, l) for f, l in rs]
    Xtr, Ytr = chunks(norm(tr), a.seq, a.seq // 2)
    Xva, Yva = chunks(norm(va), a.seq, a.seq)
    counts = np.bincount(Ytr.numpy().ravel(), minlength=C.NCLS) + 1
    wts = torch.tensor(np.clip(counts.sum() / (C.NCLS * counts), 0.2, 5.0), dtype=torch.float32)

    model = GestureNet()
    if a.init:
        model.load_state_dict(torch.load(a.init, weights_only=False)["state_dict"])
    opt = torch.optim.AdamW(model.parameters(), lr=a.lr, weight_decay=1e-2)
    sched = torch.optim.lr_scheduler.StepLR(opt, step_size=max(1, a.epochs // 3), gamma=0.5)
    best = 0.0
    for ep in range(a.epochs):
        model.train()
        perm = torch.randperm(len(Xtr))
        tot = 0.0
        for i in range(0, len(perm), a.bs):
            idx = perm[i:i + a.bs]
            logits, _ = model(augment(Xtr[idx]))
            loss = F.cross_entropy(logits.reshape(-1, C.NCLS), Ytr[idx][:, C.CTX - 1:].reshape(-1), weight=wts)
            opt.zero_grad(); loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step(); tot += loss.item() * len(idx)
        sched.step()
        model.eval()
        with torch.no_grad():
            pred = model(Xva)[0].argmax(-1)
            tgt = Yva[:, C.CTX - 1:]
            acc = (pred == tgt).float().mean().item()
            act = tgt > 0
            acc_act = (pred[act] == tgt[act]).float().mean().item() if act.any() else float("nan")
        print(f"epoch {ep + 1:3d}  loss {tot / len(Xtr):.4f}  val frame acc {acc:.3f}  (gesture frames {acc_act:.3f})")
        if acc_act >= best or ep == 0:
            best = acc_act
            os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
            torch.save({"state_dict": model.state_dict(), "mean": mean, "std": std,
                        "classes": C.CLASSES, "synthetic": bool(a.synth)}, a.out)
    print("saved", a.out, "best gesture-frame acc", round(best, 3))


if __name__ == "__main__":
    main()
