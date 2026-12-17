# Coop Lib

Coop Lib helps Borderlands 2 players share references to custom objects in co-op. It collects objects created with Command Extensions' `clone` command and registers them with the game when you load a character or join a host.

## Before you play

- Install Coop Lib and Command Extensions on every player's game.
- Use the same mod versions and enable the same content on every instance. The host doesn't send the mod files to clients.
- Run the text mod on every instance at the main menu, before pressing Play or joining. Coop Lib builds the registrations automatically.

The native networking implementation currently targets **BL2 on Windows or Proton**. TPS support is incomplete.

## Quick start for mod authors

Coop Lib picks up Command Extensions' `clone` calls automatically. Choose where to put each new object based on which items will use it.

| What you're adding | What to do |
| --- | --- |
| A part for an existing weapon or item | Clone it into the relevant existing game package. Leave the package's ownership alone. |
| A new item with its own balance and exclusive parts | Create your own package and register it under `Author_ModName`. Use the same mod name for all packages belonging to that item. |
| A cloned AI pawn balance | Use `clone` as usual. No item package registration is needed. |
| An object created outside Command Extensions | Use `netsync` once the object exists. |

### Extend an existing item

Suppose you're adding a barrel to a base game pistol. Put the clone alongside the original barrel and give it a unique name.

```text
clone GD_Weap_Pistol.Barrel.Pistol_Barrel_Alien GD_Weap_Pistol.Barrel.Pistol_Barrel_Zeta_Railworks
```

Coop Lib queues the new barrel automatically. You can now reference it in the pistol's part list. Don't call `register_asset_package` on `GD_Weap_Pistol` or `netsync` on the clone.

### Add an independent item

For a custom pistol with its own balance and exclusive barrel, create a package for your mod. Register it as soon as it exists, then clone the balance and barrel into it.

```text
clone GD_Weap_Shotgun GD_Zeta_Railworks
register_asset_package GD_Zeta_Railworks Zeta_Railworks

clone GD_Weap_Shotgun.A_Weapons GD_Zeta_Railworks.A_Weapons
clone GD_Weap_Shotgun.Barrel GD_Zeta_Railworks.Barrel
clone GD_Weap_Pistol.A_Weapons.Pistol_Dahl_5_Alien GD_Zeta_Railworks.A_Weapons.Pistol_Railworks
clone GD_Weap_Pistol.Barrel.Pistol_Barrel_Alien GD_Zeta_Railworks.Barrel.Pistol_Barrel_Railworks
```

The first line creates the outermost package. The second assigns it to the mod's asset libraries. Coop Lib automatically collects the balance and barrel as you clone them. You still need to configure the balance's part list and make the item available in your mod.

## Commands

### `register_asset_package <package> <mod_name>`

Assigns an **outermost package** to the named mod's asset libraries. The package must already exist. You can register it before or after cloning its contents, as long as you do so before the first build. Putting the command directly after package creation makes ownership easy to see.

For a mod with several packages, use the same mod name for each one. Once both packages exist, register them together.

```text
register_asset_package GD_Zeta_Railworks_Pistols Zeta_Railworks
register_asset_package GD_Zeta_Railworks_Shotguns Zeta_Railworks
```

- Use the root package, such as `GD_Zeta_Railworks`. Nested groups like `GD_Zeta_Railworks.Barrel` inherit that choice.
- Only claim packages your mod owns. Coop Lib rejects attempts to reassign a package owned by another mod or an existing game library.
- Registering a package selects where collected assets go. It doesn't scan the package for objects.

#### Choosing a mod name

Use **`Author_ModName`**, such as `Zeta_Railworks`. Use letters, numbers and underscores, keep the spelling and capitalization consistent, and leave out version numbers. Coop Lib assigns the numeric library ID for you.

Two unrelated mods using `Weapons` would share the same libraries. An author prefix helps keep them separate. Use a similarly distinctive package name, such as `GD_Zeta_Railworks_Pistols`, to avoid collisions in Unreal's object paths.

### `netsync <object>`

Queues an existing object by its full Unreal path. Use this for objects created or loaded outside the wrapped `clone` command. This example assumes another loader already created the balance.

```text
netsync GD_Zeta_Railworks.A_Weapons.Pistol_Railworks
```

Register each relevant object that the loader created. Coop Lib handles network indexing and, for supported inventory definitions, asset library registration. The object must be available on every instance when the command runs.

Objects created with `clone` are already queued. A cloned AI pawn balance, for example, needs no extra command just to register its network reference. Gameplay changes still need to run on the appropriate host or client.

## Testing your mod

Join with a second instance, then test an item generated after joining as well as one restored from a save. Check both players' views, swap the item, fast travel and reconnect. If a part disappears, check which packages contain the balance and the part.

Use Inventory Saver for persistent custom items. The numeric IDs assigned to assets can change when the active mod set changes.

For details on package GUIDs, network indices, connection negotiation and the native bindings, see [How Coop Lib registers runtime objects](NATIVE.md).

## Why package choice matters

BL2 stores a reference to each item asset in the item's serial. A **SKU** identifies a set of asset libraries. Each category, such as weapon parts or balances, has its own library within that set. Each outermost package contributing to that category gets a **sublibrary** containing its asset entries.

| Where the object lives | Which library Coop Lib uses |
| --- | --- |
| An existing base game or DLC package | The package's existing SKU |
| A new package assigned with `register_asset_package` | The named mod's SKU |
| A new package with no assignment | The base game SKU (0) |

**Choose the library around the item's balance.** A custom balance can use custom parts in its own SKU alongside stock base game parts. A vanilla balance using SKU 0 won't automatically find a barrel stored only in your mod's SKU. That barrel can disappear during serialization even if its network index is correct.

### Why existing packages and registered packages are the two preferred options

- **Extending an existing package** uses one asset entry for each new object. If the package already has a sublibrary for that category, you use no additional package slots.
- **Registering your own packages under a mod name** gives the mod its own SKU. Its packages and entries count against that SKU's limits. Multiple packages registered to the same mod name share those limits.
- **Leaving a new package unassigned** uses a shared base game package slot for each asset category it contributes to. Avoid this where possible.

Nested groups such as `GD_Zeta_Railworks.Pistols` and `GD_Zeta_Railworks.Shotguns` share the same outermost package. Their weapon parts share one sublibrary.

### How many objects fit in a SKU?

Coop Lib enforces two limits per asset category. The first limits how many distinct packages can contribute objects. The second limits how many objects each of those packages can contribute.

| Category | Package slots per SKU | Objects per package in this category | Maximum objects per SKU | Free package slots in vanilla BL2 SKU 0 |
| --- | ---: | ---: | ---: | ---: |
| Weapon types | 63 | 64 | 4,032 | 24 |
| Weapon parts | 31 | 2,048 | 63,488 | 17 |
| Item types | 255 | 256 | 65,280 | 152 |
| Item parts | 31 | 1,024 | 31,744 | 25 |
| Manufacturers | 7 | 128 | 896 | 5 |
| Balance definitions | 511 | 1,024 | 523,264 | 370 |

The maximum assumes every package fills every entry in that category. Free package counts come from the vanilla BL2 BLCMM dumps, before any mods load. They describe room for **new packages**. Existing packages may still have room for more objects.

### Why package slots usually run out first

The vanilla BL2 dumps list 335 weapon parts in `GD_Weap_Pistol`. That leaves **1,713 more entries** in its existing weapon-part sublibrary. Adding one more barrel there consumes one of those entries.

Vanilla BL2 already uses 14 of SKU 0's 31 weapon-part sublibraries. Suppose 17 mods each create one new package, clone one barrel into it and leave the package unregistered. All 31 package slots are now occupied. An 18th mod trying to add a barrel in a new package will fail to register that barrel in SKU 0, even though the other 17 packages each have 2,047 empty entries.

Those entries belong to their respective packages. A second barrel in the same package uses another entry, while a barrel in a new package needs another package slot. A balance in that same package uses the separate balance category.

When a limit is reached, Coop Lib logs an error and skips the affected asset. The object can still exist locally, but its reference may be missing when another player receives the item.
