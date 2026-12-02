"""Kronos lab runner (sandbox venv only; pinned repo commit + pinned HF revisions; no secrets, no network after load).
usage: venv/bin/python p13_kronos_run.py <tf> <coin> -> out/<tf>_<coin>.npy rows (t_pred_bar, p_up, last_close)"""
import os
import sys

import numpy as np
import pandas as pd
import torch

K = os.path.join(os.path.dirname(os.path.abspath(__file__)), "backtest_data", "p13", "kronos")
sys.path.insert(0, os.path.join(K, "src"))
from model import Kronos, KronosPredictor, KronosTokenizer  # noqa: E402

MODEL, TOK = os.environ.get("KRONOS_MODEL", "NeoQuasar/Kronos-small"), os.environ.get("KRONOS_TOK", "NeoQuasar/Kronos-Tokenizer-base")
REV = {MODEL: os.environ["KRONOS_REV"], TOK: os.environ["KRONOS_TOK_REV"]}
START = 1719792000000  # 2024-07-01
LOOK, S, BATCH = int(os.environ.get("KLOOK", 256)), 8, 16
torch.set_num_threads(int(os.environ.get("KTHREADS", "2")))
torch.manual_seed(0)
np.random.seed(0)


def main(tf, coin):
    out = os.path.join(os.environ.get("KOUT", os.path.join(K, "out")), f"{tf}_{coin}.npy")
    a = np.load(os.path.join(os.environ.get("KIN", os.path.join(K, "in")), f"{tf}_{coin}.npy"))
    done = np.load(out) if os.path.exists(out) else np.zeros((0, 3))
    tok = KronosTokenizer.from_pretrained(TOK, revision=REV[TOK])
    mdl = Kronos.from_pretrained(MODEL, revision=REV[MODEL])
    pr = KronosPredictor(mdl, tok, device="cpu", max_context=512)
    step = a[1, 0] - a[0, 0]
    stride, have = int(os.environ.get("KSTRIDE_" + tf, 1)), set(done[:, 0])
    idx = [i for i in range(LOOK, len(a) - 1) if a[i + 1, 0] >= START and a[i + 1, 0] not in have and i % stride == 0]
    rows = list(map(tuple, done))
    for b in range(0, len(idx), BATCH):
        chunk = idx[b:b + BATCH]
        dfs, xs, ys = [], [], []
        for i in chunk:
            w = a[i - LOOK + 1:i + 1]
            df = pd.DataFrame(w[:, 1:6], columns=["open", "high", "low", "close", "volume"])
            for _ in range(S):
                dfs.append(df)
                xs.append(pd.Series(pd.to_datetime(w[:, 0], unit="ms")))
                ys.append(pd.Series(pd.to_datetime([a[i, 0] + step], unit="ms")))
        preds = pr.predict_batch(dfs, xs, ys, pred_len=1, T=1.0, top_p=0.9, sample_count=1, verbose=False)
        for k, i in enumerate(chunk):
            closes = np.array([p["close"].iloc[0] for p in preds[k * S:(k + 1) * S]])
            rows.append((a[i + 1, 0], float((closes > a[i, 4]).mean()), a[i, 4]))
        np.save(out, np.array(rows))
        print(len(rows), flush=True)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
