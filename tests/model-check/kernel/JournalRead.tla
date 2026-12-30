---------------------------- MODULE JournalRead ----------------------------
CONSTANTS IdentifyFile, KeyOpenedFile, CompareLastLine
VARIABLES named, edition, phase, sampled, opened, key, last, cached, result, stable
vars == <<named, edition, phase, sampled, opened, key, last, cached, result, stable>>
\* A file's lines: the file, and which of its in-place rewrites it holds.
Lines(file) == <<file, edition[file]>>
\* A tail names its file by device and inode. Two complete files can share size and mtime.
Stamp(file) == IF IdentifyFile THEN file ELSE "same-size-and-time"
\* The file whose identity the tail checks: the open handle's, or the path's when the read began.
Checked == IF KeyOpenedFile THEN opened ELSE sampled[1]
\* A tail holds the last line it read. Two files can end with the same line.
Unchanged == key = Stamp(Checked) /\ (CompareLastLine => last = edition[Checked])

\* _adapters/files/journal.py `FileJournal.__init__`. The journal holds no tail yet.
Init == /\ named = "A" /\ edition = [file \in {"A", "B"} |-> 1] /\ phase = "idle"
        /\ key = "empty" /\ last = 0 /\ cached = <<"empty", 0>>
        /\ sampled = <<"empty", 0>> /\ opened = "A" /\ result = <<"empty", 0>>
        /\ stable = FALSE

\* External writer, exercised by packages/marimo-lens/tests/test_journal.py `test_a_record_replaced_on_disk_reads_whole_again`.
Replace == /\ named' = IF named = "A" THEN "B" ELSE "A"
           /\ stable' = IF phase \in {"open", "stat", "read", "publish"} THEN FALSE ELSE stable
           /\ UNCHANGED <<edition, phase, sampled, opened, key, last, cached, result>>

\* External writer that keeps the file and its size, exercised by packages/marimo-lens/tests/test_journal.py
\* `test_a_record_rewritten_in_place_to_the_same_size_reads_whole_again`.
Rewrite == /\ edition' = [edition EXCEPT ![named] = IF @ = 1 THEN 2 ELSE 1]
           /\ stable' = IF phase \in {"open", "stat", "read", "publish"} THEN FALSE ELSE stable
           /\ UNCHANGED <<named, phase, sampled, opened, key, last, cached, result>>

\* _adapters/files/journal.py `FileJournal._follow`. A read begins on the record path.
Begin == /\ phase \in {"idle", "returned"} /\ sampled' = Lines(named) /\ stable' = TRUE
         /\ phase' = "open"
         /\ UNCHANGED <<named, edition, opened, key, last, cached, result>>

\* _adapters/files/record_file.py `follow`. Replacement preserves existing handles.
Open == /\ phase = "open" /\ phase' = "stat" /\ opened' = named
        /\ UNCHANGED <<named, edition, sampled, key, last, cached, result, stable>>

\* _adapters/files/record_file.py `follow`. `os.fstat` on the handle names the file, and
\* `_ends_with` reads the tail's last line from it. A tail of the same file with that line
\* in place and nothing appended is returned as it is.
Stat == /\ phase = "stat"
        /\ phase' = IF Unchanged THEN "returned" ELSE "read"
        /\ result' = IF Unchanged THEN cached ELSE result
        /\ key' = Stamp(Checked)
        /\ UNCHANGED <<named, edition, sampled, opened, last, cached, stable>>

\* _adapters/files/record_file.py `follow`. The descriptor supplies the bytes, and the
\* tail keeps the last line of them.
Read == /\ phase = "read" /\ phase' = "publish" /\ cached' = Lines(opened)
        /\ last' = edition[opened]
        /\ UNCHANGED <<named, edition, sampled, opened, key, result, stable>>

\* _adapters/files/journal.py `FileJournal.read`. Return the complete parsed lines.
Publish == /\ phase = "publish" /\ phase' = "returned" /\ result' = cached
           /\ UNCHANGED <<named, edition, sampled, opened, key, last, cached, stable>>

Next == Replace \/ Rewrite \/ Begin \/ Open \/ Stat \/ Read \/ Publish
Spec == Init /\ [][Next]_vars

\* A read while the named record stays in place and as it is returns that file's lines.
\* development_docs/ports.md (Journal.read) and _adapters/files/record_file.py `Tail`
NamedRecord == phase = "returned" /\ stable => result = sampled
=============================================================================
