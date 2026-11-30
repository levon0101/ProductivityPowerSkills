"""Code shared by the skills of the productivity-power-skills plugin.

Modules:
    files    find the files of a folder (git ls-files or a folder walk)
    tokens   read text files and estimate their tokens, offline
    tree     lay out a folder tree within a line budget, folding big folders
    console  UTF-8 console output, closed pipes and argparse number types

Each skill that uses this package carries a copy of it in
skills/<name>/scripts/pps_shared, made by shared/sync_copies.py, so the skill
folder works on its own. Edit only shared/pps_shared, then run
python shared/sync_copies.py. If you are reading a copy, do not edit it.

A skill script puts its own folder first on sys.path and then imports from
its copy, for example: from pps_shared.files import list_folder
Standard library only. Nothing here imports from skills/.
"""
