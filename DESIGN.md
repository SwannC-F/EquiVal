# EquiVal design

EquiVal is a workbench: you set assumptions, it shows a value. The design makes that split visible. The assumptions live in a dark control panel on the left; the result lives on a bright stage on the right. One accent colour, mint, marks only what you changed.

## Principles

1. **Inputs dark, output bright.** The panel holds every editable assumption and nothing else. The stage holds the answer, the evidence and the analyses.
2. **Provenance is a shape, not a label.** Every number carries one mark that says where it came from. No badge, no underline, no grey caption repeating the source.
3. **One accent, one meaning.** Mint means "you set this". It is never decoration. Gains and losses use their own green and red on the stage only.
4. **One typeface.** Hanken Grotesk for everything, tabular figures for every number.
5. **Numbers first.** The value per share is the largest thing on the page; labels stay small and quiet.

## Colour

| Token | Stage (light) | Panel (dark) | Use |
|---|---|---|---|
| `--canvas` | `#ffffff` | `#17181a` | page background |
| `--stone` | `#f5f4f1` | `#1f2023` | cards, inputs at rest, table bands |
| `--ink` | `#121212` | `#f1f1f1` | primary text, reported mark |
| `--ink-2` | `#5c5c5c` | `#a3a3a3` | secondary text, market and derived marks |
| `--ink-3` | `#9a9a9a` | `#6e6e6e` | captions, reference and convention marks |
| `--rule` | `#e8e7e3` | `#2a2b2e` | dividers |
| `--you` | `#0b7a4c` (text), `#2fd18a` (mark) | `#2fd18a` | what you set |
| `--you-wash` | `#e3f8ee` | `rgba(47, 209, 138, 0.14)` | focus and edited cells |
| `--gain` / `--loss` | `#138a52` / `#c43c35` | not used | value above or below the price |

## Type

| Role | Size / weight | Notes |
|---|---|---|
| Value per share | 60 px / 700, tracking −0.04 em | the only display size |
| Company name | 28 px / 700, tracking −0.02 em | |
| Section title | 16 px / 650 | |
| Body | 14 px / 400, line height 1.5 | |
| Labels, captions | 12–13 px / 500 | `--ink-2` or `--ink-3` |

All numbers use `font-variant-numeric: tabular-nums`.

## Provenance marks

Ten-pixel glyphs, drawn in CSS, the same in the panel and on the stage:

| Mark | Source |
|---|---|
| filled circle | reported in the filings |
| triangle | market data |
| ring | derived from other numbers |
| filled square | reference data (Damodaran) |
| dashed square | convention, a modelling rule |
| mint dot with a halo | you |

Hovering or focusing a mark shows its source note.

## Components

- **Buttons.** Pills (fully rounded). Primary: black fill, white text. Quiet: transparent with a hairline border. In the panel, the primary pill is white on dark.
- **Editable cells.** Look like text at rest; a stone fill on hover; a mint wash and a mint ring on focus. An edited value turns mint, with a small "reset".
- **Delta pill.** The gap to the market price as a pill under the value: green wash for above, red wash for below.
- **Price ruler.** Value, price and the simulation band on one axis; the band in stone, its middle half darker.
- **Tables.** Hairline rows, no zebra; reported years on a stone band; totals with a black top rule.
- **Tabs.** Text tabs with a 2 px black underline on the active one.

## Layout

- Desktop: a 360 px dark panel, sticky and scrolling on its own, and the stage up to 1240 px wide.
- Below 960 px: the panel stacks above the stage, still dark, so the split stays readable on a phone.

## Not this

- No serif headlines, no grey page background: those belonged to the first version and to the Montreal study.
- No gradients, no glass, no shadows beyond a hairline.
- No second accent colour.
