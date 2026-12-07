# Glossary Map

## Contexts

- [Shared Platform](./GLOSSARY.md): workspace-wide Call of Duty: World at War 1.7 modding and Classic Mode baseline vocabulary
- [Base Zombies](./docs/contexts/base-zombies/GLOSSARY.md): modular gameplay enhancements layered onto the vanilla four-map Nazi Zombies experience
- [Zombie Gauntlet](./docs/contexts/zombie-gauntlet/GLOSSARY.md): endless multi-map progression mode chaining all four stock maps in shuffled Cycles of 5–8-round Stages with continuously climbing rounds

## Relationships

- **Base Zombies → Zombie Gauntlet**: Base Zombies enhancements are independent modular features on top of the stock four-map experience. Zombie Gauntlet implicitly enables Enhanced Mode, so they all compose into it ([ADR-0006](docs/adr/0006-three-mode-architecture-and-unified-gauntlet.md)).
- **Shared Platform ↔ Base Zombies / Zombie Gauntlet**: Both contexts share the four Stock Maps, the unmodified Classic Mode baseline, and the unified Mod Package boundary.
