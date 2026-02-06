# V20_Content_Mod

Parser utilities for extracting V20 PDF content into Foundry VTT WoD (v13+) compendium packs.

**Current focus**: most complex content first (Powers), then iterate down to simpler data. Default input is the VtM20 core book.

## Quick Start

```bash
python3 scripts/run_parser.py \
  --input-dir "/media/seagate-hub/Ardagh/The Ultimate Trove - Books (W-X)/World of Darkness (WoD) [multi]/V20A" \
  --out-dir output
```

Outputs:
- `output/packs/v20a-powers.db` (Item compendium NDJSON)
- `output/packs/v20a-macros.db` (Macro compendium NDJSON)
- `output/summary.json`

## Notes

- The parser is designed for Foundry VTT v13+ and the WoD system at:
  `/home/beskarbear/.local/share/FoundryVTT/Data/systems/worldofdarkness/`
- The Power extractor is intentionally robust and tolerant of PDF layout noise.
- Remaining extractors (weapons/armor, features, items) are stubbed for the next phase once
  power parsing is validated.
- Default PDF is `WtWf-VtM20th (core book).pdf`. Use `--pdf` to override.

## Next Steps

1. Validate `output/packs/v20a-powers.db` in Foundry (import into a compendium).
2. Adjust section mapping and dice-pool parsing for any edge cases.
3. Implement Weapons/Armor, Features, and Items in descending complexity.
