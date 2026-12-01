import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import war_room_bot as wr  # noqa: E402

FAKE_TOKEN = "123456789:FAKEtokenFAKEtokenFAKEtoken123"
FAKE_KEY = "FAKEKEY"
FAKE_CHAT = "-1009876543210"


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for k in ["TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL", "LLM_FALLBACK_MODELS",
              "STATE_FILE",
              "DRY_RUN", "RUN_MINUTES", "SCAN_INTERVAL", "FEE_PCT_SPOT", "FEE_PCT_FUTURES", "MAX_HOLD_A_HOURS",
              "MAX_HOLD_B_HOURS", "TOP_N_COINS", "USE_DERIV_SCORE", "HEALTHCHECK_URL", "MSG_PREFIX", "TG_MAX_SENDS",
              "GITHUB_ACTIONS", "CHECKPOINT_PUSH", "GITHUB_WORKSPACE", "QUIET_MODE", "DAILY_SUMMARY_UTC", "DAILY_SUMMARY_TIME", "DAILY_SUMMARY_TZ", "GITHUB_TOKEN", "GITHUB_REPOSITORY", "GITHUB_REF_NAME",
              "GITHUB_API_URL", "CHAIN_AT_MINUTE", "SPOT_SOURCES", "DATA_KEY", "BOT_SETTINGS", "LOG_DETAIL",
              "RECORDER_STATUS_URL", "REC_DIR", "REC_PUSH", "REC_LLM_MODEL", "REC_LLM_FALLBACK", "REC_AI_DAILY_CAP", "PAPER_WATCH",
              "COINALYZE_API_KEY", "SANTIMENT_API_KEY"]:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("PAPER_WATCH", "0")  # paper-watch tests switch it on themselves (no network in tests)
    monkeypatch.setenv("SCOUT_BACKSTOP", "0")  # missed-scout-run tests switch it on themselves
    monkeypatch.setenv("DOSSIERS", "0")  # Phase 13a tests switch the dossier thread on themselves
    monkeypatch.setenv("ALLCOIN", "0")  # Phase 13 tests switch the all-coin watch on themselves
    monkeypatch.setattr(wr, "TG_GAP_S", 0.0)
    yield


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", FAKE_TOKEN)
    monkeypatch.setenv("TELEGRAM_CHAT_ID", FAKE_CHAT)
    monkeypatch.setenv("STATE_FILE", str(tmp_path / "state.json"))
    c = wr.Config()
    c.min_tp1_fee_mult = 0  # fake candles have tiny ATR; the fee floor has its own test
    c.fast_trades = True  # pre-Phase-7 tests cover the fast 5m trades (FAST_TRADES=1); test_phase7.py covers off
    wr.mask_secrets(c)
    return c


@pytest.fixture
def tg(monkeypatch):
    from fakes import TGRecorder
    rec = TGRecorder()
    monkeypatch.setattr(wr, "_http_post", rec)
    return rec
