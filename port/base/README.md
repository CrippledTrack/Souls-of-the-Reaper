# Base disc

The TOML files in `config/` contain function hints for the verified USA disc.
[`rexglue_basic.py`](../../scripts/rexglue_basic.py) combines these with
the switch table and the PC feature profile to generate the RexGlue 0.16
manifest under `port/basic/`. Keep these hints separate from the
[Title Update](../title_updates/update/README.md).

See [building the game](../../docs/building-the-game.md) for supported
platforms, SDK setup, launch options and save folders.
