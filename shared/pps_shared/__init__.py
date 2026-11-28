"""Code shared by the skills of the productivity-power-skills plugin.

Modules:
    files    find the files of a folder (git ls-files or a folder walk)
    tokens   read text files and estimate their tokens, offline
    console  UTF-8 console output on Windows, macOS and Linux

A skill script puts <plugin root>/shared first on sys.path and then imports
from here, for example: from pps_shared.files import list_folder
Standard library only. Nothing here imports from skills/.
"""
