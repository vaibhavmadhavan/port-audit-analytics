from auditpulse.config import PRACTICE
from auditpulse.practice import write

write(PRACTICE.folder)
print(f"Wrote the practice set to {PRACTICE.folder}")
