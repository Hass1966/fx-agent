"""Tiny PyTorch MLP that ensembles on top of LightGBM probabilities.

The model is intentionally small (single hidden layer) — its job is to
re-rank LightGBM's output using interactions across pairs and to learn
a soft monotone mapping for calibration; not to be a heavyweight learner.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import torch
from sklearn.metrics import brier_score_loss, log_loss, roc_auc_score
from torch import nn, optim

from ..config import get_settings
from ..logging_setup import get_logger

_log = get_logger(__name__)


def _device() -> torch.device:
    settings = get_settings()
    if settings.fx_use_cuda and torch.cuda.is_available():
        return torch.device("cuda")
    return torch.device("cpu")


class EnsembleMLP(nn.Module):
    def __init__(self, in_dim: int, hidden: int = 32) -> None:
        super().__init__()
        self.net = nn.Sequential(
            nn.Linear(in_dim, hidden),
            nn.ReLU(),
            nn.Dropout(0.2),
            nn.Linear(hidden, 1),
            nn.Sigmoid(),
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.net(x).squeeze(-1)


@dataclass(slots=True)
class TorchResult:
    model: EnsembleMLP
    val_auc: float
    val_logloss: float
    val_brier: float


def train_mlp(
    X_train: np.ndarray,
    y_train: np.ndarray,
    X_val: np.ndarray,
    y_val: np.ndarray,
    *,
    epochs: int = 50,
    batch_size: int = 256,
    lr: float = 1e-3,
    seed: int = 42,
) -> TorchResult:
    torch.manual_seed(seed)
    settings = get_settings()
    torch.set_num_threads(settings.torch_num_threads)
    device = _device()
    model = EnsembleMLP(in_dim=X_train.shape[1]).to(device)
    opt = optim.Adam(model.parameters(), lr=lr)
    loss_fn = nn.BCELoss()

    Xt = torch.tensor(X_train, dtype=torch.float32, device=device)
    yt = torch.tensor(y_train, dtype=torch.float32, device=device)
    Xv = torch.tensor(X_val, dtype=torch.float32, device=device)
    yv = torch.tensor(y_val, dtype=torch.float32, device=device)

    n = Xt.shape[0]
    best_state: dict[str, torch.Tensor] | None = None
    best_val_loss = float("inf")
    patience = 8
    stale = 0
    for epoch in range(epochs):
        model.train()
        idx = torch.randperm(n, device=device)
        for s in range(0, n, batch_size):
            b = idx[s : s + batch_size]
            opt.zero_grad()
            pred = model(Xt[b])
            loss = loss_fn(pred, yt[b])
            loss.backward()
            opt.step()
        model.eval()
        with torch.no_grad():
            vpred = model(Xv)
            vloss = loss_fn(vpred, yv).item()
        if vloss < best_val_loss - 1e-5:
            best_val_loss = vloss
            best_state = {k: v.detach().clone() for k, v in model.state_dict().items()}
            stale = 0
        else:
            stale += 1
            if stale >= patience:
                break

    if best_state is not None:
        model.load_state_dict(best_state)
    model.eval()
    with torch.no_grad():
        proba = model(Xv).cpu().numpy()
    val_auc = float(roc_auc_score(y_val, proba)) if len(set(y_val.tolist())) > 1 else float("nan")
    val_ll = float(log_loss(y_val, proba, labels=[0, 1]))
    val_brier = float(brier_score_loss(y_val, proba))
    return TorchResult(model=model, val_auc=val_auc, val_logloss=val_ll, val_brier=val_brier)


def save_mlp(model: EnsembleMLP, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    torch.save(model.state_dict(), str(path))


def load_mlp(path: Path, in_dim: int) -> EnsembleMLP:
    model = EnsembleMLP(in_dim=in_dim).to(_device())
    model.load_state_dict(torch.load(str(path), map_location=_device()))
    model.eval()
    return model


def predict_proba(model: EnsembleMLP, X: np.ndarray) -> np.ndarray:
    model.eval()
    with torch.no_grad():
        t = torch.tensor(X, dtype=torch.float32, device=_device())
        return model(t).cpu().numpy()
