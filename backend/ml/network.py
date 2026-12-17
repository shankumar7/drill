"""Multi-task temporal network with masked losses for absent annotations."""
import numpy as np
import torch
from torch import nn
from .sequence import D, F, augment


def network():
    return nn.Sequential(nn.Conv1d(83, 64, 5, padding=2), nn.ReLU(),
                         nn.Conv1d(64, 64, 3, dilation=2, padding=2), nn.ReLU(),
                         nn.AdaptiveAvgPool1d(4), nn.Flatten(), nn.Linear(256, D+F+4))


def train(x, y, epochs, seed):
    torch.manual_seed(seed)
    rng = np.random.default_rng(seed)
    device = "cuda" if torch.cuda.is_available() else "cpu"
    model = network().to(device)
    optimizer = torch.optim.AdamW(model.parameters(), lr=.002)
    for _ in range(epochs):
        order = rng.permutation(len(x))
        for start in range(0, len(order), 32):
            batch = [(x[i], y[i]) for i in order[start:start+32]]
            batch += [augment(a, b, rng) for a, b in batch]
            inputs, labels = [torch.tensor(np.stack(v), device=device) for v in zip(*batch)]
            out = model(inputs.transpose(1, 2))
            loss = nn.functional.cross_entropy(out[:, :D], labels[:, :D])
            for section, fn in ((slice(D, -3), nn.functional.binary_cross_entropy_with_logits),
                                (slice(-3, None), nn.functional.smooth_l1_loss)):
                truth = labels[:, section]
                mask = truth.isfinite()
                if mask.any():
                    loss = loss + fn(out[:, section][mask], truth[mask])
            optimizer.zero_grad()
            loss.backward()
            optimizer.step()
    return model.cpu().eval(), device


@torch.inference_mode()
def predict(model, x):
    out = model(torch.as_tensor(np.stack(x)).transpose(1, 2))
    out[:, :D] = out[:, :D].softmax(1)
    out[:, D:-3] = out[:, D:-3].sigmoid()
    return out.numpy()
