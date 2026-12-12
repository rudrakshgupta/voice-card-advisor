import os

# The tests describe the sample bank. Pin them to it whatever TENANT the shell has set.
os.environ["TENANT"] = "sample_bank"
