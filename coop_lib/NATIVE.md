# How Coop Lib registers runtime objects in BL2

For a client to see a cloned barrel, three separate lookups must work.

| Question                                               | Key                                                 | Where to look                              |
| ------------------------------------------------------ | --------------------------------------------------- | ------------------------------------------ |
| Can the client resolve the host's package during join? | Package name and GUID                               | `bl2_guid_cache.py`                        |
| Which object does a replicated reference mean?         | Negotiated package range and package-local NetIndex | `package_reader.py` and `bl2_net_index.py` |
| Which asset does an inventory serial refer to?         | SKU, asset category, sublibrary and entry           | `object_management.build_asset_library`    |

A successful inventory round trip only tests the third lookup. In our LAN test the
host had both complete weapons while the client had missing references. Both
peers had the barrel at slot 5, but the connection had no range for that package.

## Follow a clone from creation to join

1. The Command Extensions wrapper in `__init__.py` receives the new object.
   For a fresh outermost package, `initialise_cloned_package` hashes the case-folded
   package path with the shared namespace and takes the first 16 digest bytes.
   This is a stable name-based identity. Two different mod versions using the
   same name get the same GUID, so peers still need matching content.
2. `initialise_package_net_data` requires empty arrays. Cloning a package can
   copy the source GUID and occupied count without its slots. We observed a
   count of 709 on a clone with no objects. Resetting it allows the first
   native insertion to trigger Unreal's package registration. Only do this
   for new clones. Loaded packages may have reserved slots and their own GUIDs.
3. `register_package_guid` publishes that identity immediately. The pending
   connection collects loaded caches during travel. Without an entry the
   client tried to download GD_CoopTest2 and failed to open a file. We keep
   one cache under Transient and let the engine allocate its map storage.
   The raw eight-byte FName is local to this process. Each peer reads its own
   FName from the package. Never copy name-table indices between processes.
4. `register_asset_for_netsync` queues objects under their outermost package.
   The host's LoadPlayerSaveGame hook or the client's ClientTravel hook calls
   `gen_net_ids`, then `build_asset_library`. Within each package the full path
   determines order. Sorting only gives identical results if both peers have
   the same original ranges and the same registration batches.
5. `gen_net_ids` reserves slots beyond all previous generations and the current
   array length. The SDK can resize reflected arrays using Unreal's allocator.
   We use two such arrays as donors and exchange their 12-byte headers with
   the package. The old buffers stay with retained donors. This costs memory
   on each extension. Never resize the donors after handing their arrays over.
6. `register_net_index` calls the native setter for each **empty** new slot.
   The engine increments the occupied count and notifies listeners when the
   count reaches one. Previously registered packages may already have a stale
   master entry. `refresh_package_maps` advances its local generation only while
   the entry is unnegotiated. The engine negotiates connection ranges.

For example, a package with 100 reserved slots and 60 occupied slots can add
two objects at indices 100 and 101. Its generation counts become [100, 102]
and its occupied count becomes 62. With a negotiated count of 102 and base
5000, slot 101 resolves at 5101. A peer limited to generation 1 cannot use it.

## Native calls and evidence

These names describe observed behavior in the inspected 32-bit BL2 executable.
They are inferred from Ghidra and the LAN tests. They are not exported symbols.
The addresses below assume an image base of `0x00400000`. At runtime the bridge
adds the RVA to the loaded module base. File offsets depend on the PE section.

| Ghidra address             | Evidence                                                                                                                                                                                                     |
| -------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `0x004B6990`               | SetNetIndex. ECX holds the UObject, one int32 is on the stack, return discards 4 bytes. Checks the package flag and calls the add/remove paths.                                                              |
| `0x00462220`               | AddNetObject fills the slot, increments UPackage + 0x7C and publishes the first occupied package.                                                                                                            |
| `0x00474FE0`, `0x00474DB0` | Master list initialization and computation of per-package base indices and counts.                                                                                                                           |
| `0x00D27640`               | GuidCache serialization passes the embedded map at +0x3C to the serializer.                                                                                                                                  |
| `0x005D1850`               | Map insertion. ECX points to the embedded map. The stack holds pointers to an output index, a pair of field pointers and a replacement flag. Return discards 12 bytes. EAX returns the output index address. |
| `0x00D2E490`, `0x00D242E0` | The pending connection collects loaded caches and consults them during package resolution.                                                                                                                   |
| `0x00D1B7B0`               | Lookup compares two FName words and copies 16 GUID bytes. Actor.GetPackageGuid also calls this routine and can fall back to a loaded package.                                                                |

The cache uses 32-byte rows. Bytes 0–7 are the FName, 8–23 are the GUID and
24–31 are hash bookkeeping. The insert routine can move storage, so read
the header again after insertion. Only our append-only map is scanned as
dense rows. The free count at map + 0x2C must be zero. That offset is relative
to the map, unlike the FName at UObject + 0x2C.

## Verification and failure handling

Call only on the game thread. A failed postcondition can occur after a native
write. Stop the test and restart the affected instance before retrying. Python
exceptions cannot recover from an invalid native pointer or calling convention.

For a new executable, verify both method signatures, the call sites and field
offsets in the disassembler before updating any constants. The SHA-256 values
cover the function bytes starting at the given RVA, including the final return
(69 bytes for SetNetIndex, 398 bytes for insertion). The GuidCache vtable RVA
is a separate check. Matching hashes alone do not establish layout compatibility.
TPS needs independent verification.

For a regression test, start two fresh instances with the same mod, without
the standalone preparation or cache scripts. Check that both can join, that
each sees both inventories, and that rejoining and changing maps still work.

- **Download failure** — compare GUIDs by package name and check cache timing.
- **Missing object** — check that NetObjects[NetIndex] points to the object
  locally, then check both connection maps for a matching range. A master
  entry can legitimately have a zero base and count before negotiation.
- **Wrong item after reload** — inspect the asset library and Inventory Saver
  records separately. A working connection cannot establish disk portability.
