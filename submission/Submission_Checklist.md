# Noon checkpoint: what to submit

| Item | Status | What to do |
|---|---|---|
| Code + data artifacts | ready | Upload `CMPE259_SprayVA_artifacts.zip` (or the folder) to Google Drive, **or** push to GitHub (below). Paste the link. |
| Demo video draft | **you record** | Follow `presentation/Demo_Video_Plan.md`, upload, and paste the link |
| Peer testing | **needs 2+ real testers** | Send `peer_testing/Tester_Guide.md`, collect `Feedback_Form.md`, and fill in `Peer_Testing_Results.md` + `My_Reviews_of_Peers.md` |

## Option A: Google Drive (fastest)
Drag `CMPE259_SprayVA_artifacts.zip` into Drive → Share → *Anyone at San Jose State with the link* → Copy link.

## Option B: GitHub
Run these in Terminal on your Mac. `.env` (your API keys) is git-ignored, so double-check that it doesn't appear in
`git status`.
```bash
cd "/Users/charan/CMPE 259"
git init && git add . && git status        # .env, .venv, .claude-chats must NOT be listed
git commit -m "CMPE 259 project: Should I Spray Today?"
# create an empty repo at https://github.com/new (name: should-i-spray-today), then:
git remote add origin https://github.com/<your-username>/should-i-spray-today.git
git branch -M main && git push -u origin main
```

## Text to paste into the submission box
> **Project artifacts:** <link> (README.md has setup/run instructions, design, evaluation and safety results;
> eval/results/ has the per-query evaluation tables; data/ has the documents and forecast scenarios)
> **Demo video (draft):** <link>
> **Peer testing:** peer_testing/Peer_Testing_Results.md (testers of my VA) and peer_testing/My_Reviews_of_Peers.md
> (my testing of my group's VAs)
