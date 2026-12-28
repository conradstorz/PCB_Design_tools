# Schematic fields

`pcb-docs` reads wiring facts from custom fields on the schematic's symbols. The names must match exactly, including capitals. `examples/cupboard-light` uses all of them.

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

`pcb-docs` doesn't check the test point fields yet.
