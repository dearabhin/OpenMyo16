"""1D-CNN + 3x LSTM gesture decoder (PyTorch)."""
import numpy as np
import torch
import torch.nn as nn
from . import config as C


class GestureNet(nn.Module):
    """Causal: output frame t depends on feature frames <= t + CTX - 1 only,
    so the exported single-step graph reproduces it exactly when streaming."""

    def __init__(self, nfeat=C.NFEAT, ctx=C.CTX, conv_ch=C.CONV_CH, hid=C.HID,
                 nlayers=C.NLAYERS, ncls=C.NCLS, dropout=0.1):
        super().__init__()
        self.conv = nn.Conv1d(nfeat, conv_ch, ctx)           # 'valid' padding
        self.drop = nn.Dropout(dropout)
        self.lstm = nn.LSTM(conv_ch, hid, num_layers=nlayers, batch_first=True)
        self.head = nn.Linear(hid, ncls)

    def forward(self, x, state=None):
        """x: [B, T, NFEAT] -> logits [B, T-CTX+1, NCLS]"""
        y = torch.relu(self.conv(x.transpose(1, 2))).transpose(1, 2)
        y, state = self.lstm(self.drop(y), state)
        return self.head(y), state


def export_weights(model):
    """Flatten a trained GestureNet into the plain numpy dict the TFLite builder uses.
    Conv weight [out,in,k] becomes a dense matrix over the flattened [k*in] context
    (oldest frame first). PyTorch and the builder share the i,f,g,o gate order."""
    sd = {k: v.detach().cpu().numpy() for k, v in model.state_dict().items()}
    cw = sd["conv.weight"]
    w = {"conv_w": cw.transpose(0, 2, 1).reshape(cw.shape[0], -1), "conv_b": sd["conv.bias"],
         "head_w": sd["head.weight"], "head_b": sd["head.bias"]}
    l = 0
    while f"lstm.weight_ih_l{l}" in sd:
        w[f"lstm{l}_w"] = np.concatenate([sd[f"lstm.weight_ih_l{l}"], sd[f"lstm.weight_hh_l{l}"]], axis=1)
        w[f"lstm{l}_b"] = sd[f"lstm.bias_ih_l{l}"] + sd[f"lstm.bias_hh_l{l}"]
        l += 1
    return {k: np.ascontiguousarray(v, dtype=np.float32) for k, v in w.items()}
