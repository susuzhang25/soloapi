from pathlib import Path

# Compatibility namespace: the gateway Django app now lives under backend/apps/gateway,
# while existing imports such as ``gateway.models`` and historical app label
# ``gateway`` remain valid.
__path__ = [str(Path(__file__).resolve().parent.parent / "apps" / "gateway")]
