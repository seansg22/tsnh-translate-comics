VENV := .venv
CT   := comic-translate
CT_REV := bafc1af

.PHONY: install run install-lite run-lite test

# --- Comic Translate (recommended: best quality) ---
# make install : clones Comic Translate at a tested commit, applies our patch, installs it (Python 3.12 via uv)
install:
	@command -v brew >/dev/null || { echo "Installing Homebrew (may ask for your Mac password)..."; NONINTERACTIVE=1 /bin/bash -c "$$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"; }
	@command -v uv >/dev/null || test -x $$HOME/.local/bin/uv || curl -LsSf https://astral.sh/uv/install.sh | sh
	@command -v claude >/dev/null || test -x $$HOME/.local/bin/claude || curl -fsSL https://claude.ai/install.sh | bash
	test -d $(CT) || git clone https://github.com/ogkalu2/comic-translate $(CT)
	cd $(CT) && git checkout -q $(CT_REV) && (git apply --check ../comic-translate.patch 2>/dev/null && git apply ../comic-translate.patch || true)
	cd $(CT) && PATH="$$HOME/.local/bin:$$PATH" uv venv -q --python 3.12 .venv && PATH="$$HOME/.local/bin:$$PATH" uv pip install -q -p .venv -r requirements.txt
	python3 -m venv $(VENV) && $(VENV)/bin/pip install -q Pillow
	@echo ""; echo "All set. Translate a comic with: make run CBZ=book.cbz"; echo "First time: run 'claude' once and sign in."

# make run CBZ=book.cbz : translates every page, writes book (VI).cbz next to it. Re-run to resume.
run:
	@test -n "$(CBZ)" || { echo "usage: make run CBZ=book.cbz"; exit 1; }
	@W="work/$$(basename "$(CBZ)" .cbz)"; mkdir -p "$$W/pages" "$$W/out"; \
	test -f "$$W/pages/ComicInfo.xml" || ls "$$W/pages"/*.jpg >/dev/null 2>&1 || unzip -q -j -o "$(CBZ)" -d "$$W/pages"; \
	test -f "$$W/guide.md" || W="$$W" B="$(CBZ)" PATH="$$HOME/.local/bin:$$PATH" $(VENV)/bin/python -c "import cbz2vi as c, os, pathlib as p; w=p.Path(os.environ['W']); t=c.comic_title(w/'pages', p.Path(os.environ['B'])); print('Title:', t); (w/'guide.md').write_text(c.claude(c.GUIDE_PROMPT.format(title=t, notes=os.environ.get('NOTES', '')), '--tools', '').strip())"; \
	PATH="$$HOME/.local/bin:$$PATH" GUIDE="$$W/guide.md" $(VENV)/bin/python claude_shim.py 8765 > "$$W/shim.log" 2>&1 & SHIM=$$!; sleep 2; \
	CT=$(CURDIR)/$(CT) CT_GPU=0 caffeinate -i $(CT)/.venv/bin/python ct_run.py "$$PWD/$$W/pages" "$$PWD/$$W/out" | tee -a "$$W/run.log"; \
	kill $$SHIM; cp "$$W/pages/ComicInfo.xml" "$$W/out/" 2>/dev/null; \
	OUT="$$(cd "$$(dirname "$(CBZ)")" && pwd)/$$(basename "$(CBZ)" .cbz) (VI).cbz"; rm -f "$$OUT"; (cd "$$W/out" && zip -q -0 "$$OUT" *.jpg $$(ls ComicInfo.xml 2>/dev/null)); echo "Done: $$OUT"

# --- cbz2vi (simple, no Comic Translate: tesseract + Claude, rougher layout) ---
install-lite:
	python3 -m venv $(VENV)
	$(VENV)/bin/pip install -q Pillow
	@command -v tesseract >/dev/null || brew install tesseract
	@command -v claude >/dev/null || echo "Install the Claude CLI and run 'claude' once to sign in."

# make run-lite CBZ=book.cbz [WORKERS=4] [MODEL=sonnet]
run-lite:
	@test -n "$(CBZ)" || { echo "usage: make run-lite CBZ=book.cbz"; exit 1; }
	PATH="$$HOME/.local/bin:$$PATH" $(VENV)/bin/python cbz2vi.py "$(CBZ)"

test:
	$(VENV)/bin/python test_cbz2vi.py
