# 04 — ML Pipeline

The model has two layers and one calibrator:

```
features
   │
   ▼
LightGBM ─── prob_lgbm
   │
   ├── meta = [features, prob_lgbm]
   ▼
PyTorch MLP ─ prob_mlp
   │
   ▼
avg = 0.5*prob_lgbm + 0.5*prob_mlp
   │
   ▼
isotonic calibrator
   │
   ▼
calibrated probability
```

Why ensemble two models? They make different errors. LightGBM is good
at threshold interactions ("when rate_diff_z > 1 AND surprise_USD > 0,
go long"); MLPs are good at smooth global combinations. Averaging
absorbs each one's mistakes when the other is right.

Why isotonic on top? Because **sizing is calibration**. The risk layer
multiplies probability-of-correctness by capital. If the model says
65% and the true frequency is 55%, sizing is biased systematically.

## `datasets.py`

```python
async def load_panel(pair: str) -> pd.DataFrame:
    ...
    rows = (
        await session.execute(
            select(FeatureSnapshot.ts, FeatureSnapshot.features, ...)
            .where(FeatureSnapshot.pair == pair)
            .order_by(FeatureSnapshot.ts.asc())
        )
    ).all()
    ...
    frame_rows = []
    for ts, feats, lab_ret, lab_dir in rows:
        rec = dict(feats or {})
        rec["ts"] = pd.to_datetime(ts)
        rec["label_next_day_return"] = lab_ret
        rec["label_next_day_direction"] = lab_dir
        frame_rows.append(rec)
    return pd.DataFrame(frame_rows).set_index("ts").sort_index()
```

We unpack the JSONB blob into one row per timestamp, then build a wide
DataFrame. SQLAlchemy returns tuples; the unpacking syntax
`for ts, feats, lab_ret, lab_dir in rows` is the cleanest way to read
multi-column query results.

### Time-ordered split

```python
def time_ordered_split(df, *, target_col, train_frac=0.7, val_frac=0.15):
    df = df.dropna(subset=[target_col]).copy()
    n = len(df)
    n_train = int(n * train_frac)
    n_val = int(n * val_frac)
    train = df.iloc[:n_train]
    val = df.iloc[n_train : n_train + n_val]
    test = df.iloc[n_train + n_val :]
```

We **never** shuffle. Time-series leakage destroys forecasting models:
a randomly-split test set leaks future information into training via
correlated features. Chronological split is the only correct option.

## `lightgbm_model.py`

```python
DEFAULT_PARAMS: dict[str, Any] = {
    "objective": "binary",
    "metric": ["binary_logloss", "auc"],
    "learning_rate": 0.05,
    "num_leaves": 31,
    "feature_fraction": 0.9,
    "bagging_fraction": 0.9,
    "bagging_freq": 5,
    "min_data_in_leaf": 30,
    "verbose": -1,
    "seed": 42,
}
```

`num_leaves=31`, `feature_fraction=0.9`, `bagging_freq=5` — a
conservative regularised setup for small (~hundreds to low thousands of
rows) tabular data. `min_data_in_leaf=30` is the most important
regulariser for small samples — it prevents single-row leaf overfit.

```python
booster = lgb.train(
    p, dtrain,
    num_boost_round=num_boost_round,
    valid_sets=[dval],
    callbacks=[
        lgb.early_stopping(early_stopping_rounds, verbose=False),
        lgb.log_evaluation(0),
    ],
)
```

Early stopping on the validation set. `verbose=False` and
`log_evaluation(0)` keep training silent — we get one row in MLflow at
the end rather than 600 lines on stdout.

Feature importance is captured at the end via `importance_type="gain"`
(total gain, not split count — more interpretable):

```python
importances = dict(zip(
    booster.feature_name(),
    booster.feature_importance(importance_type="gain").tolist(),
    strict=True,
))
```

`strict=True` on `zip` (Python 3.10+) raises if the iterables differ in
length — a defensive check against subtle bugs.

## `torch_model.py`

The MLP is intentionally tiny:

```python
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
```

One hidden layer, 32 units, 20% dropout. Its job is to add interactions
the GBM missed, not to be a heavyweight learner.

Training is plain BCE with Adam, early-stopping on val loss:

```python
loss_fn = nn.BCELoss()
opt = optim.Adam(model.parameters(), lr=lr)
...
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
```

The early-stopping pattern (`patience` + restore best state) is the
single most important thing for the MLP not to overfit.

### Device handling

```python
def _device() -> torch.device:
    settings = get_settings()
    if settings.fx_use_cuda and torch.cuda.is_available():
        return torch.device("cuda")
    return torch.device("cpu")
```

CPU by default. The flag `FX_USE_CUDA=1` is opt-in (the NUC's GPU
drivers may not be installed). Nothing else in the codebase needs to
care which device the model is on.

## `calibration.py`

Two functions and a tiny dataclass:

```python
@dataclass(slots=True)
class Calibrator:
    iso: IsotonicRegression
    def transform(self, p: np.ndarray) -> np.ndarray:
        return np.asarray(self.iso.predict(p), dtype=float)

def fit_calibration(probs, y) -> Calibrator:
    iso = IsotonicRegression(out_of_bounds="clip", y_min=1e-4, y_max=1 - 1e-4)
    iso.fit(probs, y)
    return Calibrator(iso=iso)
```

`out_of_bounds="clip"` ensures any out-of-range input gets the boundary
prediction rather than raising. `y_min`/`y_max` avoid hard 0 and 1
outputs which would blow up log-loss downstream.

### Expected Calibration Error

```python
def expected_calibration_error(probs, y, n_bins=10):
    bins = np.linspace(0, 1, n_bins + 1)
    inds = np.digitize(probs, bins) - 1
    inds = np.clip(inds, 0, n_bins - 1)
    n = len(y)
    ece = 0.0
    for b in range(n_bins):
        mask = inds == b
        if not mask.any():
            continue
        acc = float(y[mask].mean())
        conf = float(probs[mask].mean())
        ece += (mask.sum() / n) * abs(acc - conf)
    return ece
```

The textbook definition: bin predictions by confidence, compare bin
confidence to bin accuracy, weight by bin size. A perfectly calibrated
classifier has ECE = 0.

## `ensemble.py`

Combining the three pieces:

```python
@dataclass(slots=True)
class Ensemble:
    lgbm: LGBMResult
    mlp: EnsembleMLP
    calibrator: Calibrator
    feature_list: list[str]

    def predict_proba(self, X: pd.DataFrame) -> np.ndarray:
        X = X[self.feature_list]
        p_lgbm = lgb_predict(self.lgbm.booster, X)
        meta = np.concatenate([X.to_numpy(dtype=float), p_lgbm.reshape(-1, 1)], axis=1)
        p_mlp = mlp_predict(self.mlp, meta)
        avg = 0.5 * p_lgbm + 0.5 * p_mlp
        return self.calibrator.transform(avg)
```

The MLP sees both raw features and LightGBM's prediction — this is
classical stacking. The calibrator is fit on validation predictions of
the *averaged* model, so it knows about the ensemble, not the
individuals.

## `registry.py` — MLflow + our DB

```python
@contextmanager
def start_mlflow_run(run_name=None):
    settings = get_settings()
    mlflow.set_tracking_uri(settings.mlflow_tracking_uri)
    mlflow.set_experiment(settings.mlflow_experiment)
    with mlflow.start_run(run_name=run_name) as run:
        yield run
```

Why mirror in our DB? So the agent's predictions can `JOIN models ON
prediction.model_id = models.id` without round-tripping to MLflow. The
MLflow artifact store stays authoritative for the heavy stuff (model
binaries, plots).

```python
async def register_model(*, name, kind, pair, val_auc, ..., set_active=True, version=None):
    version = version or datetime.now(tz=timezone.utc).strftime("%Y%m%d.%H%M%S")
    ...
    if set_active:
        await session.execute(
            update(ModelArtifact)
            .where(ModelArtifact.name == name, ModelArtifact.pair == pair)
            .values(is_active=False)
        )
    m = ModelArtifact(name=name, version=version, kind=kind, ...)
    session.add(m)
```

Active-model promotion is atomic — we demote the old active model in
the same transaction that adds the new one. The Signal agent looks up
`is_active=True AND kind="ensemble"` so promotion is the only state
change needed.

## `monitoring.py` — drift

Population Stability Index per feature:

```python
def population_stability_index(baseline, current, *, n_bins=10, eps=1e-6):
    quantiles = np.linspace(0, 1, n_bins + 1)
    edges = np.quantile(baseline, quantiles)
    edges = np.unique(edges)
    base_counts, _ = np.histogram(baseline, bins=edges)
    cur_counts, _ = np.histogram(current, bins=edges)
    base_pct = base_counts / max(base_counts.sum(), 1)
    cur_pct = cur_counts / max(cur_counts.sum(), 1)
    psi = float(np.sum((cur_pct - base_pct) * np.log((cur_pct + eps) / (base_pct + eps))))
    return psi
```

PSI < 0.1 is stable; 0.1-0.25 minor shift; > 0.25 significant shift.
The `fx_feature_psi` Prometheus gauge exposes this per feature so
Grafana can alert.

## `train.py` — orchestrator

```python
async def train_pair(pair: str) -> dict[str, float]:
    panel = await load_panel(pair)
    if panel.empty or len(panel) < 80:
        _log.warning("train.insufficient_data", pair=pair, rows=len(panel))
        return {"rows": 0.0}
    ...
    with start_mlflow_run(run_name=f"{pair}-train"):
        mlflow.log_params({...})
        lgbm = train_lightgbm(...)
        mlflow.log_metric("lgbm_val_auc", ...)
        torch_res = train_mlp(...)
        mlflow.log_metric("mlp_val_auc", ...)
        ens = fit_ensemble(lgbm, torch_res.model, splits.X_val, y_val, ...)
        ens_p_val = ens.predict_proba(...)
        ens_ece = expected_calibration_error(ens_p_val, y_val.to_numpy())
        mlflow.log_metric("ens_val_ece", ens_ece)
        ...
        save_booster(lgbm.booster, booster_path)
        save_mlp(torch_res.model, mlp_path)
        mlflow.log_artifact(...)
        run_id = mlflow.active_run().info.run_id
    ...
    await register_model(...)
```

The whole flow is inside one MLflow run so all artifacts and metrics
land together. The `await register_model(...)` happens outside the
`with start_mlflow_run` block — by then MLflow has the artifacts; our
DB mirror just records the metadata.

## `predict.py`

At inference time we don't keep the in-memory ensemble alive between
ticks (the agent might be on a different node from training). Instead
we reload from disk:

```python
def _load_ensemble(pair, feature_list, X_val, y_val):
    booster = load_booster(MODEL_ROOT / pair / "lgbm.txt")
    p_lgb_val = lgb_predict(booster, X_val[feature_list])
    meta_val = build_meta_features(X_val[feature_list], p_lgb_val)
    mlp = load_mlp(MODEL_ROOT / pair / "mlp.pt", in_dim=meta_val.shape[1])
    p_mlp_val = mlp_predict(mlp, meta_val)
    avg = 0.5 * p_lgb_val + 0.5 * p_mlp_val
    cal: Calibrator = fit_calibration(avg, y_val.to_numpy())
    ...
    return Ensemble(lgbm=lgbm_res, mlp=mlp, calibrator=cal, ...)
```

The calibrator is re-fit on the most recent validation window each
inference call. This is cheap (isotonic on ~200 points) and keeps
calibration current even if the underlying base models drift slightly.

Feature attribution at inference is a crude proxy — `|z-score of latest
row| * |LightGBM importance|`:

```python
means = X_recent.mean()
stds = X_recent.std().replace(0, np.nan)
z = (X_latest.iloc[0] - means) / stds
attribution = {f: float(abs(z.get(f, 0.0)) * importance.get(f, 0.0)) for f in feats}
top = dict(sorted(attribution.items(), key=lambda kv: -kv[1])[:10])
```

It's not SHAP, but it's fast, deterministic, and surfaces the right
features in practice. The top-10 attributions are surfaced in the
Decisions feed for audit.

## Where to read next

- `05-rag-layer.md` — how central bank text becomes the `stance_*`
  features used here.
