# Using pcb-docs in a project

`pcb-docs` builds a board project's functional overview, section schematics and wiring table. It runs from any project's folder, so copy no scripts. The [glossary](https://github.com/conradstorz/PCB_Design_tools/blob/main/GLOSSARY.md) defines the terms used here.

**A successful build is not approval to order a board.** It means only that the documents were made and passed the checks. The designer still reviews them, and decides whether to order.

## Run it

In the project's folder, the one that contains `hardware`:

```
uvx --from git+https://github.com/conradstorz/PCB_Design_tools pcb-docs .
```

- It needs [uv](https://docs.astral.sh/uv/) and Git, and KiCad 10 once a board is drawn.
- Each run uses the newest version of the tool on GitHub.
- The exit code is 0 if everything was built. Any problem gives another exit code and a message for each problem, and leaves the earlier outputs as they were.

## Example projects

| Example | Shows |
|---|---|
| [workshop-fan](https://github.com/conradstorz/PCB_Design_tools/tree/main/examples/workshop-fan) | A board that isn't drawn yet. Its `overview.toml` explains the entries. |
| [cupboard-light](https://github.com/conradstorz/PCB_Design_tools/tree/main/examples/cupboard-light) | One drawn board, with every custom field. |
| [desk-bell](https://github.com/conradstorz/PCB_Design_tools/tree/main/examples/desk-bell) | Two drawn boards, joined by board links. |

## Start a project

If the design isn't decided yet, start with [Building the first new project](https://github.com/conradstorz/PCB_Design_tools/blob/main/docs/first-project.md).

1. **Get the overview description file.** Copy the one from workshop-fan to `hardware/overview.toml`:

   ```
   curl -f --no-clobber --create-dirs -o hardware/overview.toml https://raw.githubusercontent.com/conradstorz/PCB_Design_tools/main/examples/workshop-fan/hardware/overview.toml
   ```

   In Windows PowerShell 5, write `curl.exe` instead of `curl`. If the project already has the file, it is kept, and the example is saved beside it as `overview.toml.1`.

2. **Describe your project in it.** Replace the example's facts with your project's. Keep `from = "fuse"` for a rail that the fuse feeds directly. The file holds the purpose, boards, sections, section links, off-board connections, power path, and what each output does when power or the controller fails. For several boards, also copy the `[[board_link]]` entries from desk-bell.
3. **Keep `drawn = false`** in the `[[board]]` entry of each board that has no schematic yet. Without that line, a missing schematic stops the build.
4. **Build, and have the designer approve the overview** before drawing the schematic.
5. **Draw the schematic** in KiCad, at the path in the board's `schematic` entry, as described below.
6. **Delete `drawn = false`** and build again. If the line stays after the schematic exists, the build stops.

## Draw the schematic

[Schematic fields](https://github.com/conradstorz/PCB_Design_tools/blob/main/docs/schematic-fields.md) has the full rules. In short:

- **Sheet names:** draw one sheet for each section, directly below the top sheet, and give it exactly the section's name in `overview.toml`. To continue a section on another sheet, add a number: `Light driver (2)`.
- **Connector fields:** give each connected pin the fields `Pin 1 Voltage`, `Pin 1 Wire Color` and `Pin 1 Destination`, with the pin's own number. The destination is the connection's `to` in `overview.toml`, or the other board's name for a board link. After it you can add only a `+` or `-`, a comma and details, or both: `LED strip +` or `LED strip, wire 1`. Give the pin's net a label or power symbol. Put a no-connect flag on each unused pin.
- **Test point fields:** give each test point an `Expected Reading`, and `Calculated` with `yes` or `no`.
- **Every sheet:** use US Letter paper, and fill in the title block's date and Revision. The Revision is the board's version in `overview.toml`, such as `V1`.

## Outputs

| File | Folder |
|---|---|
| `<project>-overview.pdf` | `hardware` |
| `<project>-wiring.md` | `hardware` |
| `<board>-schematic.pdf` | Beside that board's KiCad files |

`<project>` and `<board>` are the names in `overview.toml`. While no board is drawn, only the overview is made. Commit the outputs, and don't edit them: change `overview.toml` or the schematic and build again.

## What it doesn't check

The designer must review these:

- **Written explanations:** whether the text in `overview.toml` and on the sheets is right, or is there at all on the sheets.
- **Warnings:** whether the sheets have the warnings they need.
- **The power path:** whether its supply, fuse, voltages and what each rail feeds match the schematic, or are safe.
- **Text height in the schematic:** printed text must be at least 2 mm tall. Only the overview's text is sure to be.
- **Voltages and outputs:** whether those in `overview.toml` match the schematic.
- **What the section pages show:** whether the custom fields are visible, and whether each section link's label names the other section.
- **Board links:** whether a pin's destination names the right section, connector and pin on the other board.
- **The circuit and the board layout:** the tool doesn't run KiCad's own checks.
