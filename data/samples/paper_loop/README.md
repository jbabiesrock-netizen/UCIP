# Paper-loop fixture

**This is a synthetic fixture, not chain data.** It exists so the
prediction -> observation -> settlement loop can be exercised and tested
without inventing profits from real positions.

- `prediction/` — block 1000. Two borrowers, both below health factor 1.0.
  - `0xaaaa...0001` HF 0.962, deeply underwater
  - `0xbbbb...0002` HF 0.978, marginally underwater
- `observation/` — block 1100, a later look at the same two wallets.
  - `0xaaaa...0001` HF 0.941 — still liquidatable, so its prediction
    **confirms** and is credited at the observed profit.
  - `0xbbbb...0002` HF 1.062 — the borrower topped up, so its prediction
    **misses** and earns nothing but the modelled gas cost.

Try it:

```bash
python main.py scan --offline --snapshots-dir data/samples/paper_loop/prediction --paper
python main.py paper predictions
python main.py paper observe --offline --snapshots-dir data/samples/paper_loop/observation
python main.py paper metrics
```
