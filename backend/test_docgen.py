import os
import sys
from pathlib import Path

backend_dir = Path(r"b:\College\7 SEM\BCG786 Major Project Phase II\ai\backend")
sys.path.append(str(backend_dir))

from docgen.master_doc_gen import generate_full_project_documentation
from database import SessionLocal

def main():
    repo_id = "fbb3d960-24ac-423a-bb6e-9bdb559e5778"
    with SessionLocal() as db:
        print(f"Generating docs for {repo_id}...")
        try:
            result = generate_full_project_documentation(repo_id, db)
            print(f"Validation Summary: {result.validation_summary}")
            for section in result.sections:
                print(f"Section {section.section_number}: {section.title} - Status: {section.status}")
        except Exception as e:
            print(f"Error: {e}")

if __name__ == "__main__":
    main()
