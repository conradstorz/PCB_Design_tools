# Schematic fields

`pcb-docs` reads wiring facts and expected readings from custom fields on the schematic's symbols. The names must match exactly, including capitals. `examples/cupboard-light` uses all of them, and `examples/desk-bell` shows a project with two boards.

## Connectors

Each connected pin needs three fields on the connector's symbol, with the pin's own number in the name:

| Field | Meaning | Example |
|---|---|---|
| `Pin 1 Voltage` | The voltage on the pin | `12 V DC` |
| `Pin 1 Wire Color` | The color of the wire to solder or screw in | `red` |
| `Pin 1 Destination` | What the wire's far end connects to | `Reed switch, wire 1` |

- For field wiring that keeps its cable's own color, write `cable's own` as the wire color.
- The signal is the pin's net name, so give every connected pin's net a label or power symbol. If two nets on different sheets have the same label, the table shows the sheet's name too.
- Leave an unused pin's fields out, and put a no-connect flag on it. The wiring table then lists it as unused. A pin with neither a wire nor a flag stops the build.

A part counts as a connector if its reference is J, P, X, CN, CON or TB and a number, if its symbol comes from one of KiCad's `Connector` libraries, or if it has any of these fields. Test points don't count.

## Test points

| Field | Meaning | Example |
|---|---|---|
| `Expected Reading` | What a meter should show | `6 V DC door open, 0 V door closed` |
| `Calculated` | `yes` if the reading was calculated, otherwise `no` | `yes` |

Both fields are needed on every test point. A part counts as a test point if its symbol's name starts with `TestPoint`, if its reference is TP and a number, or if it has an `Expected Reading` field.

## Agreement with the overview

The build stops if `overview.toml` and a drawn board's schematic differ in one of these. Names must match exactly, including capitals.

- **Sections:** each sheet directly below the top sheet is a section, and the sheet's name is the section's name. Sheets inside a section's sheet belong to that section. To continue a section on another sheet beside it, add a number in parentheses to its name, such as `Light driver` and `Light driver (2)`. List only `Light driver` in the overview.
- **Parts:** put every connector, and every part with a signal other than power, on a section's sheet and not on the top sheet.
- **Section links:** a net with parts in two or more sections is a section link, and its label is the signal. The direction isn't compared. If a signal joins three or more sections, list enough links to join them all; you don't need one for every pair.
- **Power:** GND and each `[[power.rail]]` name aren't section links, so don't list them as links. If the build reports a power rail as a link, add the rail to the power path under the name it has in the schematic.
- **Off-board connections:** each connected connector pin needs an `[[off_board]]` entry with the same section and signal, GND and power rails included. Pins with the same signal and far end share one entry. The pin's destination must be the entry's `to`, and can add a `+` or `-`, a comma and details, or both: `LED strip +` and `LED strip, wire 1` match `LED strip`, but `LED strip 2` and `LED strip (left)` don't.
- **Board links:** a connector pin that is wired to another board of the project needs a `[[board_link]]` entry instead of an `[[off_board]]` one, GND and power rails included. The signal must have the same name on both boards. At each end, the pin's destination must be the other board's name, and can add details in the same way: `buzzer, J2 pin 1` matches the board `buzzer`. Every drawn board is compared, so a signal that is missing at either end stops the build. Both boards must also have the same number of pins for the signal, so give each wire its own pin at both ends. The build doesn't check which section or pin of the other board the destination names: check those in the wiring table.

Give each section a name that no other section in the project has, also not on another board.

If a board has `drawn = false`, nothing on it is compared. Its board links are compared only on the other board, if that one is drawn, and the build says so.

Voltages, the power path and the outputs aren't compared.

## What the section schematic shows

`<board>-schematic.pdf` is KiCad's own export, so it shows only what the sheets show. The build can't tell whether a field is visible, so check these yourself:

- Make the fields above visible on the sheet. Show the names of the test point fields too, so that the page reads `Calculated: yes`.
- Beside each section link's label, write the section it goes to or comes from, such as `to Light driver`.

## Every sheet

The build stops if a sheet, including the top sheet, breaks one of these rules. Set all three in KiCad's page settings:

- The paper is US Letter, in either direction.
- The title block's Revision field is the board's version in `overview.toml`, such as `V1`.
- The title block has a date.

If the project has its own drawing sheet, it must print the version and the date on every page.
