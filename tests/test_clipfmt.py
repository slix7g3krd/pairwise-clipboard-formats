import pytest
import desktop.clipfmt as mod

CASES = [
    ("clp_multi_type", (1,)),
    ("clp_image_binary", (1,)),
    ("clp_latest_win", (1,)),
    ("clp_large_chunk", (1,)),
    ("clp_source_restore", (1,)),
    ("clp_dedupe_clean", (1,)),
    ("load_clipfmt", (1,)),
    ("build_clipfmt", (1,)),
    ("render_clipfmt", (1,)),
    ("validate_clipfmt", (1,)),
    ("metrics_clipfmt", (1,)),
    ("audit_clipfmt", (1,)),
    ("fallback_clipfmt", (1,)),
    ("determinism_clipfmt", (1,)),
    ("replay_clipfmt", (1,)),
]

@pytest.mark.parametrize("fn_name,args", CASES)
def test_contract(fn_name, args):
    fn = getattr(mod, fn_name)
    assert fn(*args) is not None
