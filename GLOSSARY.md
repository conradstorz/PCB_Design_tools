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

## Design documents

**Section**:
The part of a board that does one function, describable in a sentence and testable on its own. Repeated identical channels form one section.
_Avoid_: Sub-section, block, stage

**Functional overview**:
A short document showing what a project does, its sections, and how they connect to each other and the outside.
_Avoid_: Block diagram, functional design overview

**Section schematic**:
A board's schematic, divided into one sheet per section.
_Avoid_: Sub-section PDF, illustration

**Wiring table**:
A list, made from the schematic, of every connector pin with its signal, voltage, wire color and destination.
_Avoid_: Pinout, connection list

**Off-board connection**:
A connection between a section and something not on the same board.
_Avoid_: External connection

**Board link**:
An off-board connection between sections of two boards in the same project.
_Avoid_: Interconnect, inter-board connection

**Section link**:
A connection between two sections of the same board.
_Avoid_: Internal connection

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
