# Building the first new project

How to take a new circuit from an idea to an approved functional overview, and turn what you learn into a reusable interview. `pcb-docs` checks that a project's documents agree, but it can't help you decide what goes into them. Mistakes are cheapest to fix here, before anything is drawn.

For running the tool and drawing the schematic, see the [guide](guide.md). For the terms, see the [glossary](../GLOSSARY.md).

## 1. Interview

Make a folder for the project, start Claude Code in it, and run this with your own first sentence:

```
/mattpocock-skills:grill-with-docs New circuit: <what it should do>. Follow my electronics design rules. Finish with a hardware/overview.toml that pcb-docs builds, following https://github.com/conradstorz/PCB_Design_tools/blob/main/docs/guide.md
```

It asks questions in rounds, each with a recommended answer. It may also create a glossary and decision records; if you don't want them, say so at the start.

Check that these are covered before you finish:

- **Purpose:** what the project does, and whether a bought product, or a circuit without a controller, would do.
- **Outside connections:** each load, sensor and supply, with its voltage, its current and its distance from the board. Mark a value that isn't measured or in a datasheet as TBD.
- **Failure:** what each output must do when power or the controller fails, and whether anything could burn, flood or injure.
- **Location:** indoors or outdoors, the enclosure, and the field wiring.
- **Parts:** what you already own that fits.
- **V1 scope:** what the MVP must prove, and what waits for V2.

**Done when** every question is answered or marked TBD, and you have confirmed the result.

## 2. Build and approve the overview

1. Keep `drawn = false` for each board in `overview.toml`.
2. Build it from the project's folder:

   ```
   uvx --from git+https://github.com/conradstorz/PCB_Design_tools pcb-docs .
   ```

3. Read `hardware/<project>-overview.pdf`. Correct `overview.toml` and build again until it is right.

**Done when** the build succeeds and you have approved the overview. Drawing the schematic is a separate job, and a successful build is not approval to order a board.

## 3. Turn the interview into a skill

Do this in the same session, while the interview is still in its context:

```
Turn this interview into a personal skill called new-circuit, using writing-for-agents. Keep the questions that changed the design, and drop those that my design rules already answer. It ends when the overview builds and I have approved it.
```

**Done when** the skill exists. Use it to start the next project, and correct it after each one.

## What can wait

Build other tools only when a real board shows that you need them. Candidates are a parts list generator, a bring-up log template, and a checklist to run before ordering.
