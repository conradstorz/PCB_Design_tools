# Proposed improvements to pcb-docs

Status: **proposals, 2027-01-01. Nothing here is decided or built.**

They come from using `pcb-docs` (commit `13d6556`) on a project it wasn't designed around: the two DirectSense-10 V1.0.0 boards in [HVAC_Monitor](https://github.com/conradstorz/HVAC_Monitor). Their schematics were finished and frozen before the tool existed. The tool made a useful functional overview of each, but only with workarounds.

## Summary

| # | Improvement | Today's workaround | Size | Priority |
|---|---|---|---|---|
| 1 | Overview of a board whose schematic isn't in the tool's form | Point `schematic` at a file that doesn't exist | Small | High |
| 2 | Supplies without a fuse, and several supplies | Explain in the text that "fuse" doesn't mean a fuse | Medium | High |
| 3 | Version numbers such as V1.0.0 | Put the real version in the project's name | Small | High, needs a decision |
| 4 | Room for projects with several boards | Make one project per board | Small to medium | Medium |
| 5 | Say how far over the page limit an overview is | Measure it with a script | Small | Medium |
| 6 | One problem line per pin | None | Small | Medium |
| 7 | Checks and a wiring table for single-sheet schematics | Compare with the netlist in a separate script | Large | Later, needs a decision |

Do 1 to 3 first. They remove statements from the PDF that are wrong or need explaining.

## 1. Overview of a board whose schematic isn't in the tool's form

**Problem.** A board is either drawn and fully checked, or "not drawn yet". If the schematic exists, `drawn = false` stops the build. An older board fits neither, so its PDF says "(not drawn yet)" about a finished schematic.

**Proposal.** Add a third state to `[[board]]`:

```toml
[[board]]
name = "hub"
version = "V1"
schematic = "hub/directsense-10-hub.kicad_sch"
checked = false   # The schematic exists, but isn't compared with this file.
```

- The diagram's title says "(not checked against the schematic)".
- The build makes the overview only, and its output says what it skipped.
- The schematic must exist. `checked = false` together with `drawn = false` is a problem.

**Done when** the DirectSense-10 overviews build with the real schematic paths, and no longer say "not drawn yet".

## 2. Supplies without a fuse, and several supplies

**Problem.** `[power]` holds one source and one fuse, and every rail must lead back to `"fuse"`. DirectSense-10 breaks both rules:

- The electronics board runs from USB-C and has no fuse, but its overview says that +3V3 comes from "fuse".
- The project has two separate supplies: the furnace's 24 VAC through F1, and a 5 V adapter. Only one can have rails.

A reader could take a fuse that doesn't exist as protection, so this matters for safety.

**Proposal.** Allow several named supplies, and make having no fuse something to state outright:

```toml
[[power.supply]]
name = "Furnace R"
source = "The furnace's transformer"
voltage = "24 VAC"
fuse = "F1, 2 A slow-blow"

[[power.supply]]
name = "USB-C"
source = "5 V adapter in the ESP32 board's USB-C socket"
voltage = "5 V DC"
no_fuse = "A shorted sensor cable resets the ESP32 until the short is removed."

[[power.rail]]
name = "+3V3"
voltage = "3.3 V DC"
from = "USB-C"
feeds = ["Controller"]
```

- `from` is a supply or another rail. The table then shows the real origin.
- Each supply needs `fuse` or `no_fuse`, never both. `no_fuse` gives the consequence, and the PDF prints "No fuse" with it.
- Keep accepting today's `[power]` form with `from = "fuse"`, so existing projects still build.

**Done when** one overview can show both DirectSense-10 supplies, and no rail names a fuse that it doesn't pass through.

## 3. Version numbers such as V1.0.0

**Problem.** `version` must be `V1`, `V2` and so on, and each sheet's Revision must match it exactly. HVAC_Monitor numbers boards Vx.y.z, and its title blocks say `1.0.0`. The footer can only say V1, which doesn't tell V1.0.0 from V1.1.0.

**Decision needed.** This tool's [glossary](../GLOSSARY.md) defines a version as V1, V2, V3. HVAC_Monitor's standing rules use three numbers. Either:

- **a. Accept both (recommended):** allow `V1` and `V1.0.0`, and add the second form to the glossary. Existing projects don't change.
- **b. Keep V1, V2, V3:** then boards numbered x.y.z can't pass the title block check without renumbering.

With option a, also decide whether a Revision of `1.0.0` matches `V1.0.0`. KiCad's field is already labelled "Rev", so leaving out the V is common.

**Done when** a board at V1.0.0 shows that version in the footer and diagram, and passes the title block check.

## 4. Room for projects with several boards

**Problem.** The limit is two pages for the whole project. The two DirectSense-10 boards together needed four, so they became two projects. That loses the board links, and the tool can no longer compare one board's signals with the other's.

**Measured**, with about 696 points of height on a page:

| Diagram | Height in points |
|---|---|
| Hub, both boards in one project | 1057 |
| Electronics, both boards in one project | 469 |
| Hub, as its own project, before splitting a section | 879 |

**Proposal.** Two parts, each useful alone:

- **Limit pages by board:** allow two pages for each board instead of two for the project.
- **Use the empty space:** a board without section links leaves the right 40% of its diagram blank, while its off-board labels wrap in a narrow column. Give those labels the unused width.

**Done when** both DirectSense-10 boards build as one project, joined by board links, with no signal left out.

## 5. Say how far over the page limit an overview is

**Problem.** The message is "the overview needs more than two pages; shorten the text or show fewer items". It doesn't say by how much or where, so fixing it is trial and error. The hub took four builds.

**Proposal.** Add the page count and the tallest sections:

```
Problem: the overview needs 3 pages, and the limit is 2.
  Tallest sections: "Sensor terminals" (479 points), "Control wiring" (224 points).
  A section can't be split between pages, so dividing a tall one may help.
```

**Done when** the message names the page count and the tallest sections.

## 6. One problem line per pin

**Problem.** A pin without wiring fields gives three problems: voltage, wire color and destination. On scratch copies of the real schematics, with `drawn = false` removed:

| Board | Problems | Of these, missing pin fields | Pins |
|---|---|---|---|
| Hub | 440 | 303 | 101 |
| Electronics | 235 | 141 | 47 |

The problems that matter most are hard to find among them, such as having no sheet for each section.

**Proposal.**

- Give one line per pin: `connector J1, pin 1: has no voltage, wire color or destination`.
- List problems with the structure first: sheets, paper, version, then pins.
- If a board has no section sheets at all, say so in one line with a link to the guide, and leave out the problems that follow from it.

**Done when** the hub's report starts with its missing section sheets, and has one line for each pin.

## 7. Checks and a wiring table for single-sheet schematics

**Problem.** The agreement check and the wiring table need one sheet per section and three fields on each connected pin. All seven HVAC_Monitor schematics are a single sheet with no such fields. Meeting the rules means redrawing them, which a frozen board doesn't allow.

The facts to check are already in the netlist. A short script compared the DirectSense-10 descriptions with it, connector by connector, and found no mismatches.

**Proposal.** Let `overview.toml` say which parts make up a section, for boards without section sheets:

```toml
[[section]]
name = "24 VAC supply"
board = "hub"
parts = ["F1", "J4", "R1-R3", "R12-R14"]
does = "Feeds R through fuse F1, then the condensate switch."
```

- The agreement check uses `parts` in place of sheets.
- One connector can serve two sections, as ribbon connector J6 does, so this also needs a way to assign single pins.
- The wiring table could take voltages and far ends from `[[off_board]]`, and mark wire colors as not given.
- No section schematic is made, because there are no section sheets.

**Decision needed.** Is the tool for new boards only, or for existing ones too? Section sheets are better for new boards, and a second way to define sections weakens that rule. If few older boards need it, improvement 1 is enough.

**Done when** the DirectSense-10 descriptions are compared with their unchanged schematics, and a wrong signal stops the build.

## Smaller points

- **Supply line:** the PDF prints the voltage in parentheses after the source text. "+3V3 comes from the electronics board (24 VAC)" read as if +3V3 were 24 VAC, until the sentence was reordered. Print `Supply: 24 VAC. <source>` instead.
- **Pinning the tool:** the guide's command always uses the newest version, so a rebuild of a frozen board's documents can change them. Show how to pin a commit (`...PCB_Design_tools@<commit>`), and consider printing the tool's version in the footer.

## Test case

DirectSense-10 V1.0.0 is a good test project for all of these: two boards, two ribbon cables, two supplies, one fuse and no outputs of its own. Its descriptions were added in [HVAC_Monitor pull request 16](https://github.com/conradstorz/HVAC_Monitor/pull/16).
