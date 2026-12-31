# Backups

What is in a backup file, when a restore is refused, and how to undo one.
For the walkthrough, see [Backup and Restore](../backup-and-restore.md).

## What is in the file

A backup is a single `.zip` file containing:

- **All race data** (`trusty-track.db`): everything about every race,
  including racers, dens, heats, results, settings, and the
  [activity log](roles-and-permissions.md#the-activity-log). It is saved
  safely even if the timer records a heat while the backup is running.
- **Photos** (`uploads/`): the racer and car photographs, so restoring a
  race brings its pictures back too.
- **Backup details** (`manifest.json`): when the backup was taken and which
  version of Trusty Track created it.

The file is named for the date and time it was taken.

## What a backup does not contain

**Stored [instant-replay](../instant-replay.md) clips are never included**,
whether or not [**Keep replay clips**](../instant-replay.md#keeping-clips-longer)
is turned on. Replay clips live in their own folder outside `uploads/`, and
backups skip them on purpose: videos of the finish line are large and often
show children in the background, so they should not ride along inside a
backup archive by accident. Restoring a backup always starts with no stored
clips.

## What a restore does

Restoring replaces **everything** currently in the app with the backup's
contents, then reloads the page back onto **Settings → Backup**, with a
message naming when the restored backup was taken. Other open screens (displays, the check-in tablet, a second operator tab)
automatically refresh their race list. Any screen that was open to one specific race (such as a
display's Live view or Race Control) stays where it is, so refresh those
screens by hand once the restore is done.

Nothing is touched unless the whole file checks out first, so a refused
restore leaves your current data untouched.

## When a restore is refused

| Message | What it means |
| --- | --- |
| **Not a readable Trusty Track backup** | The file is damaged or is not a backup (for example, a photo or the wrong zip file) |
| **Taken from a newer version of Trusty Track** | The backup holds data this version does not understand yet. Update Trusty Track and try again |

A backup from an **older** version restores fine and is updated
automatically.

## Undoing a restore

> [!NOTE]
> This is an advanced recovery step that involves renaming files on your
> computer.

When you restore a backup, Trusty Track saves a safety copy of what was
replaced right beside the restored files in its data folder:

- `trusty-track.db.pre-restore`
- `uploads.pre-restore/`

To undo a restore:

1. **Quit Trusty Track first.** Never replace database files while the app
   is running.
2. Open Trusty Track's data folder (`~/.trustytrack` by default, or the data
   folder listed in your [Mac](../user/install-mac.md#where-your-data-is-stored)
   or [Windows](../user/install-windows.md#where-your-data-is-stored) install
   guide).
3. Move or delete `trusty-track.db` and `uploads/`, then rename
   `trusty-track.db.pre-restore` to `trusty-track.db` and
   `uploads.pre-restore/` to `uploads/`.
4. Start Trusty Track again.

Only the **most recent** restore is kept this way: if you restore twice, the
first safety copy is overwritten.

## Who can do it

Operator-only once [an operator PIN is set](roles-and-permissions.md),
because a backup holds every racer's name and photograph and a restore
replaces a running event. With no PIN set, anyone on the network can do either, which
is one more reason to set one.
