# PCB Design

The language used when designing, ordering and bringing up hand-built circuit boards.

## Versions

**Version**:
One ordered board design, numbered V1, V2, V3. Fixes made by hand to a built board do not make a new version.
_Avoid_: Revision, rev

**MVP**:
V1 of a board, which exists to prove the concept.
_Avoid_: Prototype

**Bring-up**:
The first staged power-up and checking of a newly built board.

**Proven**:
Said of a version whose bring-up is complete and which has done its real job for 7 days without a fault or reset.
_Avoid_: Tested, working

## Wiring

**Field wiring**:
Wires that leave the enclosure to reach equipment, sensors or supplies elsewhere.
_Avoid_: External wiring, thermostat wires

**Harness**:
A set of soldered wires that joins headers and parts inside one enclosure.
_Avoid_: Cable, loom

## Parts

**Module**:
A bought, ready-made board that is fitted to our board as a single part.
_Avoid_: Breakout, shield

**Socketed module**:
A module that plugs into the board and lifts out without soldering.

**Non-socketed module**:
A module soldered straight to the board.
_Avoid_: Soldered-down module, direct-mount module

## Voltage

**Nominal voltage**:
The voltage a supply is named for, AC or DC, such as 24 VAC. Its real peak can be higher.
_Avoid_: Rated voltage
