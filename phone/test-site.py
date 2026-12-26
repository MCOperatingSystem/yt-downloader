"""The tests' small video site (tests/site_.py), as a program: prints its address and stays on."""
import os, sys, tempfile, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tests"))
import site_
print(site_.serve(tempfile.mkdtemp()), flush=True)
time.sleep(3600)
