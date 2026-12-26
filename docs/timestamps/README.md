# Timestamps

`KVRM-RELEASE-MANIFEST-1.txt` lists the commit, tree and paper digest of each
KVRM release, plus the KVRM-COR-003 fix. The `.ots` file beside it is an
[OpenTimestamps](https://opentimestamps.org) proof for those exact bytes.

```
pip install opentimestamps-client
ots upgrade KVRM-RELEASE-MANIFEST-1.txt.ots
ots info KVRM-RELEASE-MANIFEST-1.txt.ots
```

`ots verify` also works, with a local Bitcoin node. A new proof is pending until
a Bitcoin block includes it, which usually takes a few hours.

The proof shows that the manifest existed no later than that block. It does not
show who wrote it, that it is correct, or who was first. Do not edit the
manifest: a later list is a new file with its own proof.
