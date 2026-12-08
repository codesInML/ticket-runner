"""Offline integration checks: real temporary git repo, fake gh and CommandCode."""

import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import unittest

RUNNER = Path(__file__).resolve().parents[1]
OSMANI_SKILLS = ("incremental-implementation", "test-driven-development", "code-simplification",
                 "security-and-hardening", "api-and-interface-design", "debugging-and-error-recovery",
                 "performance-optimization", "doubt-driven-development", "code-review-and-quality",
                 "git-workflow-and-versioning", "frontend-ui-engineering", "observability-and-instrumentation",
                 "documentation-and-adrs", "deprecation-and-migration", "ci-cd-and-automation",
                 "browser-testing-with-devtools", "shipping-and-launch", "planning-and-task-breakdown",
                 "to-tickets")
# A tiny app for the runtime checks: it refuses to start without the serveEnv token.
SERVE = """import http.server, os
assert os.environ.get('VERIFY_TOKEN') == 's3cret-token', 'serveEnv not loaded'
class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b'hello from the app')
    def log_message(self, *args):
        pass
http.server.HTTPServer(('127.0.0.1', int(os.environ['PORT'])), Handler).serve_forever()
"""
READY = "python3 -c \"import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:' + os.environ['PORT'])\""


def free_port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


def planned(body, blocked_by=""):
    """An Osmani-planned sub-ticket in the shared ticket template."""
    return (f"## Parent\n#207\n\n## What to build\n{body}\n\n## Acceptance criteria\n- [ ] It works\n\n"
            f"## Verification\n- [ ] Tests: npm test\n\n## Files likely touched\n- src/a.ts\n\n## Scope\nS\n"
            + (f"\n## Blocked by\n- {blocked_by}\n" if blocked_by else ""))


class RunnerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / "README.md").write_text("Project\n")
        self.git("init", "-b", "test")
        self.git("config", "user.email", "test@example.com")
        self.git("config", "user.name", "Test")
        self.git("add", ".")
        self.git("commit", "-qm", "Initial")
        self.bin = self.root / "fake-bin"
        self.bin.mkdir()
        self.issues = [{"number": 209, "title": "First slice", "body": "Parent #207", "state": "OPEN"},
                       {"number": 210, "title": "Second slice", "body": "Parent #207\n## Blocked by\n#209", "state": "OPEN"}]
        self.fake("gh", """import json, os, re, sys
from pathlib import Path
args=sys.argv[1:]
with open(os.environ['CALL_LOG'], 'a') as f: f.write(json.dumps(args)+'\\n')
none={'totalCount':0, 'nodes':[]}
issues_file = Path(os.environ['ISSUE_STATE'])
issues = json.loads(issues_file.read_text()) if issues_file.exists() else {'created': [], 'closed': []}
root = Path(os.environ['ROOT'])
label_file = root / 'labels.json'
board = json.loads(label_file.read_text()) if label_file.exists() else {'known': [], 'issues': {}}
restricted = os.environ.get('LABELS_MUST_EXIST') == '1'
writes = (['issue', 'edit'], ['issue', 'close'], ['issue', 'comment'], ['label', 'create'])
if args[:2] in writes or (args[:2] == ['issue', 'view'] and any('labels' in a for a in args)):
    if (root / 'gh-down').exists():
        print('Post "https://api.github.com/graphql": dial tcp 140.82.121.5:443: i/o timeout', file=sys.stderr)
        sys.exit(1)
    if (root / 'gh-denied').exists() and args[:2] != ['issue', 'view']:
        print('HTTP 403: Resource not accessible by integration', file=sys.stderr)
        sys.exit(1)
def everything():
    found = json.loads(os.environ['ISSUES']) + issues['created']
    for issue in found:
        if issue['number'] in issues['closed']: issue['state'] = 'CLOSED'
    return found
if args[:2] == ['issue', 'list']:
    if os.environ.get('DISCOVERY_DELAY'):
        Path(os.environ['ROOT'], 'discovery.log').write_text('started')
        __import__('time').sleep(float(os.environ['DISCOVERY_DELAY']))
    print(json.dumps(everything()))
elif args[:2] == ['issue', 'create']:
    n = 400 + len(issues['created'])
    opt = lambda name: args[args.index(name)+1]
    issues['created'].append({'number': n, 'title': opt('--title'), 'body': Path(opt('--body-file')).read_text(),
                              'state': 'OPEN'})
    issues_file.write_text(json.dumps(issues))
    if os.environ.get('CREATE_RESULT_LOST') == 'crash': os.kill(os.getppid(), 9)
    if os.environ.get('CREATE_RESULT_LOST'): sys.exit(1)
    print('https://github.com/acme/engine/issues/%d' % n)
elif args[:2] == ['issue', 'close']:
    issues['closed'].append(int(args[2]))
    issues_file.write_text(json.dumps(issues))
elif args[:2] == ['issue', 'edit']:
    names = lambda flag: args[args.index(flag)+1].split(',') if flag in args else []
    for name in names('--add-label') + names('--remove-label'):
        if restricted and name not in board['known']:
            print("failed to update https://github.com/acme/engine/issues/%s: '%s' not found" % (args[2], name), file=sys.stderr)
            sys.exit(1)
    mine = [l for l in board['issues'].get(args[2], []) if l not in names('--remove-label')]
    board['issues'][args[2]] = mine + [l for l in names('--add-label') if l not in mine]
    label_file.write_text(json.dumps(board))
elif args[:2] == ['label', 'create']:
    board['known'].append(args[2])
    label_file.write_text(json.dumps(board))
elif args[:2] == ['issue', 'view'] and any('labels' in a for a in args):
    found = next((i for i in everything() if i['number'] == int(args[2])),
                 {'title': 'Epic title', 'body': os.environ.get('PARENT_BODY', ''), 'state': 'OPEN'})
    print(json.dumps({'labels': [{'name': l} for l in board['issues'].get(args[2], [])], 'state': found['state'],
                      'title': found['title'], 'body': found['body']}))
elif args[:2] == ['issue', 'view'] and any('body' in a for a in args):
    print(json.dumps({'title': 'Epic title', 'body': os.environ.get('PARENT_BODY', '')}))
elif args[:2] == ['issue', 'view']: print('CLOSED')
elif args[:2] == ['repo', 'view']: print('main')
elif args[0] == 'pr':
    store = Path(os.environ['PR_STATE'])
    prs = json.loads(store.read_text()) if store.exists() else []
    opt = lambda name: args[args.index(name)+1]
    if args[1] == 'list':
        print(json.dumps([{'number': p['number'], 'url': p['url']} for p in prs
                          if p['head'] == opt('--head') and p['state'] == 'OPEN']))
    elif args[1] == 'view':
        p = next(p for p in prs if p['number'] == int(args[2]))
        print(json.dumps({'state': p['state'], 'headRefOid': p['oid'], 'headRefName': p['head']}))
    elif args[1] == 'create':
        n = 300 + len(prs)
        prs.append({'number': n, 'url': 'https://github.com/acme/engine/pull/%d' % n, 'head': opt('--head'),
                    'base': opt('--base'), 'title': opt('--title'), 'body': Path(opt('--body-file')).read_text(),
                    'state': 'OPEN', 'oid': __import__('subprocess').check_output(['git','rev-parse','HEAD'], text=True).strip()})
        print(prs[-1]['url'])
    elif args[1] == 'edit':
        p = next(p for p in prs if p['number'] == int(args[2]))
        p['body'] = Path(opt('--body-file')).read_text()
        p['oid'] = __import__('subprocess').check_output(['git','rev-parse','HEAD'], text=True).strip()
    elif args[1] == 'checks':
        sys.exit(int(os.environ.get('CHECKS_RC', '0')))
    elif args[1] == 'merge':
        next(p for p in prs if p['number'] == int(args[2]))['state'] = 'MERGED'
    store.write_text(json.dumps(prs))
elif args[:2] == ['api', 'graphql']:
    query=next(a for a in args if a.startswith('query='))
    repo={'nameWithOwner':'acme/engine', 'parent':{'subIssues':none}}
    repo.update({alias:{'blockedBy':none} for alias in re.findall(r'(i\\d+): issue', query)})
    print(json.dumps({'data':{'repository':repo}}))
elif args[0] == 'api':
    print('987654')
""")
        self.fake("command-code", """import json, os, re, subprocess, sys
from pathlib import Path
args=sys.argv[1:]
if args[:2] == ['mcp', 'list']:
    print(os.environ.get('MCP_LIST', 'No MCP servers configured'))
    sys.exit(0)
with open(os.environ['AGENT_LOG'], 'a') as f:
    __import__('fcntl').flock(f, 2)  # the epic reviewers run at once
    f.write(json.dumps(args)+'\\n')
prompt=args[args.index('-p')+1]
mode=os.environ.get('MODE', 'success')
resumed=args[args.index('--resume')+1] if '--resume' in args else None
cap=mode in ('cap', 'cap-commit') and not resumed
def done(text, session, subtype='success', rc=0):
    print(json.dumps({'type':'result', 'subtype':subtype, 'sessionId':session, 'finalText':text}))
    sys.exit(rc)
def commit(name, text):
    Path(name).write_text(text)
    subprocess.run(['git', 'add', name], check=True)
    subprocess.run(['git', 'commit', '-qm', 'Change ' + name], check=True)
def ids(after):
    return re.search(after + r' ([A-Z0-9, ]+)', prompt)[1].replace(' ', '').split(',')
if 'You are the verifier' in prompt:
    import urllib.request
    port = os.environ.get('TEST_PORT')
    seen = urllib.request.urlopen('http://127.0.0.1:' + port).read().decode().strip() if port else 'no app'
    if mode == 'verifier-edit': Path('work.txt').write_text('verifier edit')
    if mode == 'verifier-new-file': Path('new-runtime-output.txt').write_text('created during checks')
    if mode == 'verifier-ignored-file': Path('runtime-output.log').write_text('created during checks')
    if mode == 'verifier-cap' and not resumed: done('', 'verify-session', 'max_turns', 8)
    fail = mode in ('verify-fail', 'verify-fail-always') and (mode == 'verify-fail-always' or not Path('fixed.txt').exists())
    path = re.search(r'(\\S+/checks.md)', prompt)[1]
    checks = re.findall(r'^- (C\\d+):', Path(path).read_text(), re.M)
    rows = [('FAILED' if fail else 'VERIFIED') + ' ' + checks[0] + ' GET / answered ' + seen]
    rows += ['UNVERIFIABLE ' + cid + ' needs production data' for cid in checks[1:]]
    if mode == 'verifier-contradictory': rows[0] = rows[0].replace('VERIFIED', 'FAILED')
    if mode == 'verifier-missing': rows = []
    done('## RESULTS\\n' + '\\n'.join(rows) + '\\n' + ('VERIFY=FAIL' if fail else 'VERIFY=PASS'), 'verify-session')
if 'You write the launch plan' in prompt:
    if mode == 'plan-cap' and not resumed: done('', 'plan-session', 'max_turns', 8)
    done('## Pre-launch checklist\\n- [x] Tests pass (verify report)\\n## Residual risk\\n- UNVERIFIABLE: needs '
         'production data\\n## Rollback plan\\n- Revert the merge commit', 'plan-session')
if 'verify stage failed' in prompt:
    if mode == 'repair-cap' and not resumed: done('', 'repair-session', 'max_turns', 8)
    if mode == 'repair-protected': commit('AGENTS.md', 'changed by the repair')
    commit('other.txt' if mode == 'repair-noop' else os.environ.get('REQUIRED_FIX', 'fixed.txt'), 'fixed')
    done('STATUS=NEEDS_HUMAN' if mode == 'repair-human' else 'STATUS=COMPLETE', 'repair-session')
if 'You are the repair reviewer' in prompt:
    fail = mode == 'repair-review-fail'
    done('## FINDINGS\\n' + ('- R1 BLOCKING fixed.txt:1 — wrong fix — cat fixed.txt' if fail else 'None.') + '\\n'
         + ('VERDICT=FAIL' if fail else 'VERDICT=PASS'), 'repair-review-session')
if 'You are taking over issue' in prompt:
    if mode == 'escalate-cap' and not resumed: done('', 'escalate-session', 'max_turns', 8)
    if mode == 'escalate-human': done('STATUS=NEEDS_HUMAN', 'escalate-session')
    commit('escalated-' + Path.cwd().name + '.txt', 'unblocked')
    done('STATUS=COMPLETE', resumed or 'escalate-session')
if 'did not end with the required VERDICT line' in prompt:
    done('VERDICT=PASS' if mode == 'review-missing-once' else 'Review complete.', resumed)
if 'You are the ticket reviewer' in prompt:
    if mode in ('review-missing', 'review-missing-once'): done('## BLOCKING\\nNone.\\n## DEFERRED\\nNone.', 'ticket-review-session')
    if mode == 'review-edit': Path('work.txt').write_text('reviewer edit')
    if mode == 'review-cap' and not resumed: done('', 'ticket-review-session', 'max_turns', 8)
    fail=mode == 'review-fail-always' or (mode == 'review-fail-once' and 'after one fix round' not in prompt) \
        or (mode == 'review-fail-until-escalated' and not Path('escalated-' + Path.cwd().name + '.txt').exists())
    done('## BLOCKING\\n' + ('- a.ts:1 wrong' if fail else 'None.') + '\\n## DEFERRED\\n- old bug in b.ts:2\\n'
         + ('VERDICT=FAIL' if fail else 'VERDICT=PASS'), 'ticket-review-session')
if 'did not end with the required end line' in prompt:
    done(re.search(r'as it stands: ([A-Z_-]+=[A-Z_-]+)', prompt)[1] if mode.endswith('-once') else 'Report above.', resumed)
if 'You are an epic reviewer' in prompt:
    letter = re.search(r'numbered ([A-Z])1', prompt)[1]
    if mode in ('epic-missing', 'epic-missing-once') and letter == 'D':
        done('## INTEGRATION\\nThe tickets fit.\\n## FINDINGS\\n- D1 DEFERRED b.ts:2 — old bug in b.ts:2 — seen in b.ts', 'epic-D')
    if mode == 'epic-cap' and letter == 'D' and not resumed: done('', 'epic-D', 'max_turns', 8)
    found = {'D': ['- D1 DEFERRED b.ts:2 — old bug in b.ts:2 — seen in b.ts']}.get(letter, [])
    if mode in ('fix', 'fix-not-fixed', 'fix-regression', 'fix-empty', 'dispute', 'writer-bad') and letter == 'D':
        found.append('- D2 BLOCKING a.ts:1 — the total counts twice — a.ts:1 adds it again')
    if mode in ('fix', 'fix-not-fixed', 'fix-regression', 'fix-empty', 'writer-bad') and letter == 'G':
        found.append('- G1 BLOCKING a.ts:1 — the total is wrong — a.ts:1')
    if mode == 'self-withdraw': found = ['- %s1 BLOCKING a.ts:1 — maybe wrong — guessed' % letter]
    if mode == 'mixed-findings': found += ['- %s2 DEFERRED a.ts:1 — valid' % letter, '- `%s3` BLOCKING a.ts:1 — malformed' % letter]
    if mode == 'collision' and letter == 'A': found = ['- A1 BLOCKING a.ts:1 — broken — evidence']
    blocking = any('BLOCKING' in f for f in found) and mode != 'review-contradict'
    if mode == 'review-contradict': found.append('- %s9 BLOCKING z.ts:1 — broken — z.ts:1' % letter)
    done('## INTEGRATION\\nThe tickets fit.\\n## FINDINGS\\n' + ('\\n'.join(found) or 'None.') + '\\n'
         + ('VERDICT=FIX-FIRST' if blocking else 'VERDICT=SHIP'), 'epic-' + letter)
if 'Cross-examination' in prompt or 'Self-check for epic' in prompt:
    verb = 'DISPUTED' if mode == 'dispute' else 'WITHDRAWN' if mode == 'self-withdraw' else 'CONFIRMED'
    answers = [] if mode == 'cross-missing' else ['- %s %s a.ts:1 shows it' % (i, verb) for i in ids('exactly once:')]
    if mode == 'cross-empty': answers = ['- %s %s' % (i, verb) for i in ids('exactly once:')]
    if mode == 'cross-end-missing-once': done('## ANSWERS\\n' + '\\n'.join(answers) + '\\n## WITHDRAWN\\nNone.', resumed or 'check-session')
    if mode == 'stray-withdraw':
        done('## ANSWERS\\n' + '\\n'.join(answers) + '\\n## WITHDRAWN\\n- D1 WITHDRAWN the fix verdict, not the finding\\nCHECK=DONE',
             resumed or 'check-session')
    done('## ANSWERS\\n' + '\\n'.join(answers) + '\\n## WITHDRAWN\\nNone.\\nCHECK=DONE', resumed or 'check-session')
if 'You are the ticket writer' in prompt:
    drafts = Path(re.search(r'its own file (\\S+)/NN-short-slug.md', prompt)[1])
    confirmed = re.findall(r'^- ([A-Z]\\d+) BLOCKING', prompt, re.M)
    if mode == 'writer-bad': confirmed = confirmed[:1]
    (drafts / '01-fix-the-total.md').write_text(
        '# Fix the total\\n## What to build\\nCount the total once.\\n## Acceptance criteria\\n- [ ] Counted once\\n'
        '## Verification\\n- [ ] Tests: npm test\\n## Files likely touched\\n- a.ts\\n## Scope\\nXS\\n'
        '## Blocked by\\nNone\\n## Findings\\n' + ', '.join(confirmed) + '\\n')
    done('STATUS=COMPLETE', resumed or 'writer-session')
if 'Follow-up review for epic' in prompt:
    letter = re.search(r'numbered on from ([A-Z])', prompt)[1]
    verb = 'NOT FIXED' if mode == 'fix-not-fixed' else 'FIXED'
    fixes = ['- %s %s a.ts:1 counts once' % (i, verb) for i in ids('IDs:')]
    if mode == 'fix-empty': fixes = ['- %s FIXED' % i for i in ids('IDs:')]
    new = ['- D3 BLOCKING c.ts:1 — the fix crashes — c.ts:1'] if mode == 'fix-regression' and letter == 'D' else []
    done('## FIXES\\n' + '\\n'.join(fixes) + '\\n## FINDINGS\\n' + ('\\n'.join(new) or 'None.') + '\\nFOLLOW-UP=DONE',
         resumed or 'follow-session')
if 'Repair review for epic' in prompt:
    letter, number = re.search(r'numbered on from ([A-Z])(\\d+)', prompt).groups()
    repair = os.environ.get('REPAIR', 'fixed')
    verb = 'NOT FIXED' if repair == 'not-fixed' else 'FIXED'
    fixes = ['- %s %s a.ts:1 counts once' % (i, verb) for i in ids('IDs:')]
    new = ['- %s%s BLOCKING d.ts:1 — the repair crashes — d.ts:1' % (letter, number)] if repair == 'regression' else []
    done('## FIXES\\n' + '\\n'.join(fixes) + '\\n## FINDINGS\\n' + ('\\n'.join(new) or 'None.') + '\\nREPAIR=DONE',
         resumed or 'epic-repair-session')
if mode in ('parallel', 'parallel-conflict'):
    if 'stopped with conflicts' in prompt:
        Path('shared.txt').write_text('209 and 210\\n')
        subprocess.run(['git', 'add', 'shared.txt'], check=True)
        subprocess.run(['git', '-c', 'core.editor=true', 'rebase', '--continue'], check=True)
        done('STATUS=COMPLETE', 'ticket-session')
    number = Path.cwd().name
    import time
    root = Path(os.environ['ROOT'])
    (root / 'fake-bin' / ('parallel-ready-' + number)).write_text('ready')
    deadline = time.monotonic() + 10
    while not all((root / 'fake-bin' / ('parallel-ready-' + n)).exists() for n in ('209', '210')):
        if time.monotonic() >= deadline: raise RuntimeError('parallel start barrier timed out')
        time.sleep(.02)
    if number == '210':
        state = root / '.scratch/run-tickets-commandcode/207/state.json'
        while json.loads(state.read_text()).get('209', {}).get('status') != 'done':
            if time.monotonic() >= deadline: raise RuntimeError('first integration timed out')
            time.sleep(.02)
    commit('shared.txt' if mode == 'parallel-conflict' else 'ticket-' + number + '.txt', number)
    done('STATUS=COMPLETE', 'ticket-session')
if 'did not end with the required STATUS line' in prompt:
    done('STATUS=COMPLETE' if mode == 'missing-once' else 'Still finishing up', resumed)
if mode in ('no-change', 'no-change-dirty') and Path.cwd().name == '209':
    if mode == 'no-change-dirty': Path('work.txt').write_text('left uncommitted')
    done('Closed the tracker issues.\\nSTATUS=COMPLETE', 'ticket-session')
if os.environ.get('PROBE'):
    with open(os.environ['PROBE'], 'a') as f:
        f.write(json.dumps({'link': os.path.islink('local.cfg'), 'deps': os.path.exists('deps/lib.txt')}) + '\\n')
if mode == 'edit-config': Path(os.environ['ROOT'], '.scratch/epics/207/.agents/ticket-runner.json').write_text('{}')
if mode == 'commit-config':
    Path('.agents/ticket-runner.json').write_text('{"gate": ["false"]}')
    subprocess.run(['git', 'add', '.agents/ticket-runner.json'], check=True)
work = 'work-%s.txt' % Path.cwd().name if mode == 'human-until-answered' else 'work.txt'
Path(work).write_text('partial' if cap else str(len(Path(os.environ['AGENT_LOG']).read_text())))
if not cap or mode == 'cap-commit':
    subprocess.run(['git', 'add', work], check=True)
    subprocess.run(['git', 'commit', '-qm', 'Implement ticket'], check=True)
if mode == 'empty': sys.exit(0)
if mode == 'error':
    print(json.dumps({'type':'result', 'subtype':'error', 'finalText':'STATUS=COMPLETE'}))
    sys.exit(6)
asking = mode == 'human-until-answered' and Path.cwd().name == '209' and not Path(os.environ['ROOT'], 'answered').exists()
text = 'Finished the work' if mode in ('missing', 'missing-once') else 'STATUS=NEEDS_HUMAN' \
    if mode in ('human', 'escalate-human', 'escalate-cap') or asking else 'STATUS=COMPLETE'
print(json.dumps({'type':'event', 'event':{'type':'tool_running'}}))
print(json.dumps({'type':'result', 'subtype':'max_turns' if cap else 'success', 'sessionId':'ticket-session',
                  'finalText':text}))
sys.exit(8 if cap else 0)
""")
        skill = self.root / "skill.md"
        skill.write_text("Implement the ticket.")
        self.skills = self.root / "skills"
        for name in OSMANI_SKILLS:
            (self.skills / name).mkdir(parents=True)
            (self.skills / name / "SKILL.md").write_text(f"# {name}\nSee ../../references/definition-of-done.md\n")
        (self.root / "references").mkdir()
        (self.root / "references" / "definition-of-done.md").write_text("Done means done.\n")
        (self.root / ".gitignore").write_text("fake-bin/\n*.log\nskill.md\nskills/\nreferences/\nprs.json\n"
                                            "issues.json\nlabels.json\ngh-down\ngh-denied\nanswered\n")
        (self.root / "AGENTS.md").write_text("# Agents\n")
        self.git("add", ".gitignore", "AGENTS.md")
        self.git("commit", "-qm", "Test setup")
        remote = tempfile.TemporaryDirectory()
        self.addCleanup(remote.cleanup)
        self.origin = Path(remote.name) / "origin.git"
        subprocess.run(["git", "init", "-q", "--bare", str(self.origin)], check=True)
        self.git("remote", "add", "origin", str(self.origin))
        self.env = dict(os.environ, PATH=f"{self.bin}:{os.environ['PATH']}",
                        COMMANDCODE_BIN=str(self.bin / "command-code"), IMPLEMENT_SKILL=str(skill),
                        AGENT_SKILLS_DIR=str(self.skills), PARENT_BODY="## Checkpoint: after #210\n- [ ] Tests pass",
                        CALL_LOG=str(self.root / "gh.log"), AGENT_LOG=str(self.root / "agents.log"),
                        ROOT=str(self.root), PR_STATE=str(self.root / "prs.json"),
                        ISSUE_STATE=str(self.root / "issues.json"), TICKET_RUNNER_NO_WAIT="1")
        for name in ('BACKEND', 'IMPL_MODEL', 'IMPL_EFFORT', 'IMPL_MAX_TURNS', 'EPIC_REVIEW_MODEL', 'EPIC_REVIEW_EFFORT', 'EPIC_REVIEW_MAX_TURNS',
                     'WORKFLOW', 'TICKET_REVIEW_MODEL', 'TICKET_REVIEW_EFFORT', 'TICKET_REVIEW_MAX_TURNS',
                     'VERIFY_MODEL', 'VERIFY_EFFORT', 'VERIFY_MAX_TURNS', 'GATE_CMDS', 'INSTALL_CMD',
                     'LAUNCH_PLAN_MODEL', 'LAUNCH_PLAN_EFFORT', 'LAUNCH_PLAN_MAX_TURNS',
                     'ESCALATE_MODEL', 'ESCALATE_EFFORT', 'ESCALATE_MAX_TURNS'):
            self.env.pop(name, None)
        self.configure(gate=['true'])

    def fake(self, name, source):
        path = self.bin / name
        path.write_text("#!/usr/bin/env python3\n" + source)
        path.chmod(0o755)

    def checkout(self):
        """Where the epic branch is checked out: its worktree during a run's life, else the main folder."""
        tree = self.root / ".scratch/epics/207"
        return tree if tree.is_dir() else self.root

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.checkout(), text=True, stderr=subprocess.DEVNULL).strip()

    def free_main_folder(self):
        """A person hands the epic branch over; the helpers here keep it checked out between runs to inspect it."""
        branch = subprocess.run(["git", "branch", "--show-current"], cwd=self.root, capture_output=True, text=True)
        if branch.stdout.strip() == "test":
            subprocess.run(["git", "switch", "-q", "--detach"], cwd=self.root, capture_output=True)
            self.freed = True

    def argv(self, *args):
        return [str(RUNNER / "bin/ticket-runner"), "207", *([] if "--branch" in args else ["--branch", "test"]), *args]

    def first_run_env(self):
        """An epic's first run has to name its backend and workflow; later runs reuse what it saved."""
        if (self.root / ".scratch/run-tickets-commandcode/207/state.json").exists():
            return {}
        return {"BACKEND": self.env.get("BACKEND", "commandcode"), "WORKFLOW": self.env.get("WORKFLOW", "pocock")}

    def run_script(self, *args, mode="success"):
        env = dict(self.env, **self.first_run_env(), ISSUES=json.dumps(self.issues), MODE=mode)
        self.free_main_folder()
        result = subprocess.run(self.argv(*args), cwd=self.root, env=env, capture_output=True, text=True)
        if getattr(self, "freed", False) and self.checkout() == self.root:
            subprocess.run(["git", "switch", "-q", "test"], cwd=self.root, capture_output=True)
            self.freed = False
        return result

    def run_osmani(self, *args, mode="success"):
        return self.run_script("--workflow", "osmani", *args, mode=mode)

    def plan_osmani(self):
        self.issues[0]["body"] = planned("First slice")
        self.issues[1]["body"] = planned("Second slice", blocked_by="#209")

    def configure(self, commit=True, **config):
        (self.checkout() / ".agents").mkdir(exist_ok=True)
        config.setdefault('gate', ['true'])
        (self.checkout() / ".agents/ticket-runner.json").write_text(json.dumps(config))
        if commit:
            self.git("add", ".agents/ticket-runner.json")
            if self.git("diff", "--cached", "--name-only"):
                self.git("commit", "-qm", "Configure the runner")

    def calls_made(self):
        log = self.root / "agents.log"
        return len(log.read_text().splitlines()) if log.exists() else 0

    def board(self):
        path = self.root / "labels.json"
        return json.loads(path.read_text()) if path.exists() else {'known': [], 'issues': {}}

    def labels(self, n):
        return self.board()['issues'].get(str(n), [])

    def unlabel(self, n):
        """A person removes needs-human on GitHub."""
        board = self.board()
        board['issues'][str(n)].remove('needs-human')
        (self.root / 'labels.json').write_text(json.dumps(board))

    def gh_calls(self):
        return [json.loads(line) for line in (self.root / "gh.log").read_text().splitlines()]

    @staticmethod
    def model(call):
        return call[call.index('-m')+1]

    @staticmethod
    def prompt(call):
        return call[call.index('-p')+1]

    def state(self):
        return json.loads((self.root / ".scratch/run-tickets-commandcode/207/state.json").read_text())

    def calls(self):
        return [json.loads(line) for line in (self.root / "agents.log").read_text().splitlines()]

    KINDS = (('You are the verifier', 'verifier'), ('verify stage failed', 'repair'),
             ('You are the repair reviewer', 'repair review'), ('You write the launch plan', 'launch plan'),
             ('You are an epic reviewer', 'epic review'), ('Cross-examination', 'cross'), ('Self-check for epic', 'cross'),
             ('You are the ticket writer', 'ticket writer'), ('Follow-up review for epic', 'follow-up'),
             ('Repair review for epic', 'epic repair'),
             ('You are the ticket reviewer', 'ticket review'), ('You are taking over issue', 'escalate'),
             ('found blocking problems in your work', 'fix'), ('did not end with the required STATUS', 'status nudge'),
             ('did not end with the required VERDICT', 'verdict nudge'),
             ('did not end with the required end line', 'end-line nudge'))

    def kinds(self):
        return [next((kind for marker, kind in self.KINDS if marker in self.prompt(c)), 'implement')
                for c in self.calls()]

    def call(self, kind, index=-1):
        return [c for c, k in zip(self.calls(), self.kinds()) if k == kind][index]

    def prs(self):
        return json.loads((self.root / "prs.json").read_text())

    def test_default_implements_in_order_then_deepseek_and_glm_cross_examine(self):
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = self.calls()
        self.assertEqual(self.kinds(), ['implement', 'implement', 'epic review', 'epic review', 'cross', 'launch plan'])
        self.assertEqual(calls[0][calls[0].index('-m')+1], 'deepseek/deepseek-v4.1-flash')
        self.assertEqual({self.model(self.call('epic review', i)) for i in (0, 1)},
                         {'deepseek/deepseek-v4.1-flash', 'z-ai/glm-5.3-flash'})
        cross = self.call('cross')  # Only glm has a finding of deepseek's to answer.
        self.assertEqual((self.model(cross), cross[cross.index('--resume')+1]), ('z-ai/glm-5.3-flash', 'epic-G'))
        self.assertIn('exactly once: D1', self.prompt(cross))
        self.assertEqual(self.model(self.call('launch plan')), 'deepseek/deepseek-v4.1-flash')
        self.assertEqual(calls[0][calls[0].index('--max-turns')+1], '500')
        state = self.state()
        self.assertEqual(state['210']['status'], 'done')
        self.assertEqual(state['_review']['status'], 'ship')
        self.assertEqual(state['_review']['findings']['D1']['outcome'], 'confirmed')
        closes = [c[:3] for c in self.gh_calls() if c[:2] == ['issue', 'close']]
        self.assertEqual(closes, [['issue', 'close', '209'], ['issue', 'close', '210']])
        self.assertNotIn(['issue', 'close', '207'], closes)  # The epic stays open.
        self.assertEqual(self.run_script('--resume').returncode, 0)
        self.assertEqual(len(self.calls()), 6)  # Every stage still holds for this head.
        self.assertEqual(len([c for c in self.gh_calls() if c[:2] == ['issue', 'close']]), 2)

    def check_cap_resume(self, mode):
        failed = self.run_script(mode=mode)
        self.assertEqual(failed.returncode, 1)
        self.assertEqual(self.state()['209']['status'], 'turn-cap')
        self.assertTrue((self.root / '.scratch/worktrees/209/work.txt').exists())
        base = self.state()['209']['base']
        result = self.run_script('--resume', '--max-turns', '1000')
        self.assertEqual(result.returncode, 0, result.stderr)
        resumed = self.calls()[1]
        self.assertEqual(resumed[resumed.index('--resume')+1], 'ticket-session')
        self.assertEqual(resumed[resumed.index('--max-turns')+1], '1000')
        self.assertEqual(self.state()['209']['base'], base)

    def test_cap_preserves_work_and_resumes_exact_session(self):
        self.check_cap_resume('cap')

    def test_cap_after_commit_still_resumes_incomplete_ticket(self):
        self.check_cap_resume('cap-commit')

    def check_failure(self, mode, expected):
        result = self.run_script(mode=mode)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.state()['209']['status'], expected)
        self.assertEqual(len(self.calls()), 1)

    def test_complete_ticket_without_commits_is_done_and_unblocks_its_dependents(self):
        result = self.run_script(mode='no-change')
        self.assertEqual(result.returncode, 0, result.stderr)
        state = self.state()
        self.assertEqual((state['209']['status'], state['210']['status']), ('done', 'done'))
        self.assertEqual(self.kinds(), ['implement', 'implement', 'epic review', 'epic review', 'cross', 'launch plan'])
        self.assertEqual(self.labels(209), ['agent-done'])
        self.assertIn(['issue', 'close', '209'], [c[:3] for c in self.gh_calls()])
        self.assertFalse((self.root / '.scratch/worktrees/209').exists())
        self.assertEqual(self.git('branch', '--list', 'cc/207/209'), '')
        self.assertEqual(list((self.root / '.scratch/run-tickets-commandcode/207/209').glob('gate-*.log')), [])

    def test_osmani_skips_the_ticket_review_of_a_ticket_without_commits(self):
        self.plan_osmani()
        result = self.run_osmani(mode='no-change')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.kinds(), ['implement', 'implement', 'ticket review', 'epic review', 'epic review',
                                        'cross', 'launch plan'])
        self.assertNotIn('ticketReview', self.state()['209'])
        self.assertIn('makes no\ncommit and still ends STATUS=COMPLETE', self.prompt(self.calls()[0]))

    def test_complete_ticket_without_commits_but_a_dirty_worktree_needs_a_human(self):
        result = self.run_script(mode='no-change-dirty')
        self.assertEqual(result.returncode, 1)
        record = self.state()['209']
        self.assertEqual(record['status'], 'needs-human')
        self.assertIn('commits=0, dirty=True', record['reason'])
        self.assertEqual(len(self.calls()), 1)
        self.assertEqual((self.root / '.scratch/worktrees/209/work.txt').read_text(), 'left uncommitted')

    def test_missing_verdict_asks_the_session_once_then_proceeds(self):
        result = self.run_script(mode='missing-once')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.kinds(), ['implement', 'status nudge', 'implement', 'status nudge', 'epic review',
                                        'epic review', 'cross', 'launch plan'])
        nudge = self.calls()[1]
        self.assertEqual(nudge[nudge.index('--resume')+1], 'ticket-session')
        self.assertEqual((self.state()['209']['status'], self.state()['210']['status']), ('done', 'done'))
        self.assertEqual((self.root / '.scratch/run-tickets-commandcode/207/209/final.txt').read_text(),
                         'Finished the work')

    def test_missing_verdict_twice_halts_downstream(self):
        result = self.run_script(mode='missing')
        self.assertEqual(result.returncode, 1)
        record = self.state()['209']
        self.assertEqual(record['status'], 'needs-human')
        self.assertIn('status=MISSING', record['reason'])
        self.assertEqual(self.kinds(), ['implement', 'status nudge'])

    def test_empty_output_halts_downstream(self):
        self.check_failure('empty', 'no-output')

    def test_provider_error_cannot_pass_even_with_complete_text(self):
        self.check_failure('error', 'provider-error')

    def test_first_run_must_name_workflow_defaults_to_codex_then_reuses_them(self):
        env = dict(self.env, ISSUES=json.dumps(self.issues), MODE='success')
        self.free_main_folder()
        def bare(*args, **extra):
            return subprocess.run(self.argv(*args), cwd=self.root, env=dict(env, **extra), capture_output=True, text=True)
        for args, extra, message in (((), {}, '--workflow is required'),
                                     (('--backend', 'commandcode'), {}, '--workflow is required'),
                                     (('--backend', 'commandcode'), {'WORKFLOW': ''}, '--workflow is required')):
            result = bare('--dry-run', *args, **extra)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(message, result.stderr)
        # No backend named and none saved: codex, said so, and refused here for want of its CLI and login.
        result = bare('--dry-run', '--workflow', 'pocock', CODEX_BIN='/no/such/codex', CODEX_HOME=str(self.root / 'none'))
        self.assertEqual(result.returncode, 1)
        self.assertIn('Backend: codex (default)', result.stdout)
        self.assertIn('Codex binary not found', result.stderr)
        self.assertFalse((self.root / '.scratch/run-tickets-commandcode/207/state.json').exists())
        self.assertEqual(self.calls_made(), 0)
        for args, extra in ((('--backend', 'commandcode', '--workflow', 'pocock'), {}),
                            ((), {'BACKEND': 'commandcode', 'WORKFLOW': 'pocock'})):
            self.assertEqual(bare('--dry-run', *args, **extra).returncode, 0)
        first = bare('--backend', 'commandcode', '--workflow', 'osmani', '--skip-plan-check', '--only', '209')
        self.assertEqual(first.returncode, 0, first.stderr)
        meta = self.state()['_meta']
        self.assertEqual((meta['backend'], meta['workflow']), ('commandcode', 'osmani'))
        again = bare('--dry-run', '--skip-plan-check')  # no flags: the saved backend and workflow
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertIn('Backend: commandcode', again.stdout)
        self.assertIn('ticket review', again.stdout)

    def test_old_state_without_saved_settings_still_runs_without_flags(self):
        folder = self.root / '.scratch/run-tickets-commandcode/207'
        folder.mkdir(parents=True)
        (folder / 'state.json').write_text(json.dumps({'_meta': {'branch': 'main', 'epicBase': self.git('rev-parse', 'HEAD')}}))
        result = subprocess.run([str(RUNNER / 'bin/ticket-runner'), '207', '--dry-run'], cwd=self.root,
                                env=dict(self.env, ISSUES=json.dumps(self.issues), MODE='success'),
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('Backend: commandcode', result.stdout)
        self.assertIn('Workflow: pocock', result.stdout)

    def test_only_one_command_is_installed(self):
        self.assertEqual([p.name for p in (RUNNER / 'bin').iterdir()], ['ticket-runner'])

    def test_commandcode_defaults_never_name_luna(self):
        self.plan_osmani()
        result = self.run_osmani('--dry-run')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('luna', result.stdout.lower())
        self.assertIn('ticket review minimax/minimax-m3.1-flash @ high', result.stdout)
        self.assertIn('z-ai/glm-5.3-flash @ high', result.stdout)
        self.assertIn('verify        minimax/minimax-m3.1-flash @ high', result.stdout)

    def test_commandcode_refuses_luna_from_any_flag_or_variable(self):
        self.plan_osmani()
        for args, extra in ((('--model', 'luna'), {}), (('--model', 'gpt-6-luna'), {}),
                            (('--ticket-review-model', 'gpt-6-luna,glm'), {}), (('--verify-model', 'luna'), {}),
                            ((), {'EPIC_REVIEW_MODEL': 'luna'}), (('--escalate-model', 'openai/gpt-6-luna'), {})):
            with self.subTest(args=args, extra=extra):
                self.env.update(extra)
                result = self.run_osmani('--dry-run', *args)
                for name in extra:
                    self.env.pop(name)
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertIn('is Luna, which commandcode no longer runs', result.stderr)
        self.assertEqual(self.calls_made(), 0)

    def test_a_saved_luna_ticket_review_moves_to_the_current_reviewer(self):
        self.plan_osmani()
        self.assertEqual(self.run_osmani('--only', '209', mode='review-fail-always').returncode, 1)
        path = self.root / '.scratch/run-tickets-commandcode/207/state.json'
        state = json.loads(path.read_text())
        state['209']['ticketReview'].update(model='gpt-6-luna', sessionId='luna-session')
        path.write_text(json.dumps(state))
        before = self.calls_made()
        self.run_osmani('--resume', '--only', '209', mode='review-fail-always')
        models = [self.model(c) for c in self.calls()[before:]]
        self.assertTrue(models)
        self.assertNotIn('gpt-6-luna', models)
        review = self.state()['209']['ticketReview']
        self.assertEqual(review['model'], 'z-ai/glm-5.3-flash')  # odd #209's reviewer
        self.assertNotEqual(review.get('sessionId'), 'luna-session')

    def test_model_aliases_select_supported_effort(self):
        for alias, model, effort in [('flash', 'deepseek/deepseek-v4.1-flash', 'max'),
                                     ('flash-fast', 'deepseek/deepseek-v4.1-flash-fast', 'max'),
                                     ('muse', 'meta/muse-spark-1.3-contributor', 'xhigh'),
                                     ('minimax', 'minimax/minimax-m3.1-flash', 'max'),
                                     ('glm', 'z-ai/glm-5.3-flash', 'max')]:
            with self.subTest(model=alias):
                result = self.run_script('--dry-run', '--model', alias)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(f'{model}/{effort}', result.stdout)
        self.assertEqual(self.run_script('--dry-run', '--model', 'muse', '--effort', 'max').returncode, 2)

    def test_launch_plan_runs_on_deepseek_or_glm_and_never_claude(self):
        result = self.run_script('--launch-plan-model', 'glm')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.model(self.call('launch plan')), 'z-ai/glm-5.3-flash')
        self.assertEqual(self.call('launch plan')[self.call('launch plan').index('--effort')+1], 'high')
        self.assertEqual(self.run_script('--dry-run', '--launch-plan-model', 'claude').returncode, 2)
        self.env['LAUNCH_PLAN_MODEL'] = 'claude'
        result = self.run_script('--dry-run')
        self.assertEqual(result.returncode, 2)
        self.assertIn('--launch-plan-model must be one of deepseek, glm', result.stderr)

    def test_final_flags_are_gone(self):
        for flag in ('--final-only', '--no-final-review', '--final-review', '--final-model'):
            with self.subTest(flag=flag):
                self.assertEqual(self.run_script('--dry-run', flag, 'x' if flag == '--final-model' else '--dry-run'
                                                 ).returncode, 2)

    def test_dry_run_does_not_write_or_edit(self):
        result = self.run_script('--dry-run', '--model', 'glm')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('z-ai/glm-5.3-flash', result.stdout)
        self.assertFalse((self.root / '.scratch').exists())
        self.assertFalse((self.root / 'agents.log').exists())
        self.assertEqual(len((self.root / 'gh.log').read_text().splitlines()), 2)  # issue list + native links

    def test_dependency_cycle_fails_before_agents(self):
        self.issues[0]['body'] += '\n## Blocked by\n#210'
        result = self.run_script()
        self.assertEqual(result.returncode, 1)
        self.assertIn('Dependency cycle', result.stderr)
        self.assertFalse((self.root / 'agents.log').exists())

    def test_human_gate_defers_dependents_and_epic_review(self):
        result = self.run_script(mode='human')
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.state()['209']['status'], 'awaiting-human')
        self.assertEqual(len(self.calls()), 1)
        self.assertNotIn('_review', self.state())

    def test_epic_only_rejects_unfinished_epic(self):
        result = self.run_script('--epic-only')
        self.assertEqual(result.returncode, 1)
        self.assertFalse((self.root / 'agents.log').exists())

    def test_a_dirty_main_folder_is_left_alone_and_invalid_budget_rejected(self):
        (self.root / 'unrelated.txt').write_text('user work')
        result = self.run_script('--no-epic-review')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.root / 'unrelated.txt').read_text(), 'user work')
        self.assertEqual(self.run_script('--max-turns', '0').returncode, 2)

    def test_a_dirty_epic_worktree_is_preserved_and_refused(self):
        self.assertEqual(self.run_script('--only', '209').returncode, 0)
        (self.checkout() / 'unrelated.txt').write_text('user work')
        result = self.run_script('--only', '210')
        self.assertEqual(result.returncode, 1)
        self.assertIn('Dirty .scratch/epics/207', result.stderr)
        self.assertEqual((self.checkout() / 'unrelated.txt').read_text(), 'user work')
        self.assertEqual(len(self.calls()), 1)

    # ── epic branch and epic worktree ────────────────────────────────────

    def publish_main(self):
        """origin gets a `main` the local copy has fallen behind."""
        self.git('branch', 'main')
        self.git('push', '-q', 'origin', 'main')
        other = self.origin.parent / 'other'
        subprocess.run(['git', 'clone', '-q', '-b', 'main', str(self.origin), str(other)], check=True)
        (other / 'latest.txt').write_text('latest')
        for args in (['add', 'latest.txt'], ['-c', 'user.email=x@y', '-c', 'user.name=X', 'commit', '-qm', 'Latest'],
                     ['push', '-q', 'origin', 'main']):
            subprocess.run(['git', *args], cwd=other, check=True)
        return other

    def show(self, ref, path):
        return subprocess.run(['git', 'show', f'{ref}:{path}'], cwd=self.root, capture_output=True, text=True)

    def test_branch_is_required_on_the_first_run_then_saved(self):
        env = dict(self.env, **self.first_run_env(), ISSUES=json.dumps(self.issues), MODE='success')
        self.free_main_folder()
        bare = [str(RUNNER / 'bin/ticket-runner'), '207', '--no-epic-review']
        result = subprocess.run(bare, cwd=self.root, env=env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 1)
        self.assertIn('--branch is required', result.stderr)
        self.assertFalse((self.root / 'agents.log').exists())
        result = subprocess.run([*bare, '--dry-run'], cwd=self.root, env=env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 1)
        self.assertIn('A real run would refuse: --branch is required', result.stderr)
        self.git('branch', 'feat/x')
        self.assertEqual(self.run_script('--only', '209', '--branch', 'feat/x').returncode, 0)
        self.assertEqual(self.state()['_meta']['branch'], 'feat/x')
        again = subprocess.run([*bare, '--only', '210'], cwd=self.root, env=env, capture_output=True, text=True)
        self.assertEqual(again.returncode, 0, again.stderr)
        result = self.run_script('--only', '210', '--branch', 'feat/other')
        self.assertEqual(result.returncode, 1)
        self.assertIn('merges into feat/x, not feat/other', result.stderr)

    def test_new_branch_starts_from_the_latest_target_on_origin_and_tickets_merge_into_it(self):
        self.publish_main()
        self.git('switch', '-q', 'main')  # Local main is behind, and the runner leaves this folder alone.
        before = self.git('rev-parse', 'HEAD')
        result = self.run_script('--no-epic-review', '--branch', 'feat/payments')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('feat/payments created from main', result.stdout)
        self.assertEqual(self.show('feat/payments', 'latest.txt').stdout, 'latest')
        self.assertEqual(self.show('feat/payments', 'work.txt').returncode, 0)
        self.assertEqual(self.git('branch', '--show-current'), 'main')
        self.assertEqual(self.git('rev-parse', 'HEAD'), before)
        self.assertFalse((self.root / 'work.txt').exists())
        self.assertEqual(self.state()['_meta']['prBase'], 'main')

    def test_from_starts_the_branch_there_and_becomes_the_pull_request_target(self):
        self.git('branch', 'feat/payments')
        result = self.run_script('--branch', 'feat/refunds', '--from', 'feat/payments')
        self.assertEqual(result.returncode, 0, result.stderr)
        [pr] = self.prs()
        self.assertEqual((pr['head'], pr['base']), ('feat/refunds', 'feat/payments'))
        self.assertEqual(self.state()['_meta']['from'], 'feat/payments')
        self.assertEqual(self.run_script('--epic-only', '--branch', 'feat/refunds', '--from', 'feat/payments').returncode, 0)

    def test_pr_base_names_the_target_and_a_new_branch_starts_there(self):
        self.git('branch', 'develop')
        self.git('push', '-q', 'origin', 'develop')
        result = self.run_script('--branch', 'feat/x', '--pr-base', 'develop')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('feat/x created from develop', result.stdout)
        self.assertEqual(self.prs()[0]['base'], 'develop')
        result = self.run_script('--epic-only', '--pr-base', 'other')
        self.assertEqual(result.returncode, 1)
        self.assertIn("pull request goes to develop, not other", result.stderr)

    def test_pr_base_outranks_from_which_outranks_the_config(self):
        self.configure(prBase='config-target')
        self.git('branch', 'feat/start')
        self.assertIn('pull request into feat/start', self.run_script(
            '--dry-run', '--branch', 'feat/x', '--from', 'feat/start').stdout)
        self.assertIn('pull request into named', self.run_script(
            '--dry-run', '--branch', 'feat/x', '--from', 'feat/start', '--pr-base', 'named').stdout)
        self.assertIn('pull request into config-target', self.run_script('--dry-run', '--branch', 'feat/x').stdout)

    def test_from_is_refused_on_a_branch_that_already_exists(self):
        self.git('branch', 'feat/x')
        self.git('branch', 'feat/start')
        result = self.run_script('--branch', 'feat/x', '--from', 'feat/start')
        self.assertEqual(result.returncode, 1)
        self.assertIn('--from feat/start cannot apply: feat/x already exists', result.stderr)

    def test_a_branch_only_on_origin_gets_a_local_copy_and_one_that_is_behind_catches_up(self):
        other = self.publish_main()
        subprocess.run(['git', 'push', '-q', 'origin', 'main:refs/heads/feat/remote'], cwd=other, check=True)
        result = self.run_script('--no-epic-review', '--branch', 'feat/remote')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('feat/remote created from origin', result.stdout)
        self.assertEqual(self.show('feat/remote', 'latest.txt').stdout, 'latest')
        (self.root / '.scratch/run-tickets-commandcode/207/state.json').unlink()
        self.git('branch', 'feat/behind', 'test')
        subprocess.run(['git', 'push', '-q', 'origin', 'main:refs/heads/feat/behind'], cwd=other, check=True)
        self.assertEqual(self.run_script('--dry-run', '--branch', 'feat/behind').returncode, 0)
        self.assertEqual(self.show('feat/behind', 'latest.txt').returncode, 128)  # A dry run changes nothing.
        self.assertEqual(self.run_script('--no-epic-review', '--branch', 'feat/behind').returncode, 0)
        self.assertEqual(self.show('feat/behind', 'latest.txt').stdout, 'latest')

    def test_a_branch_that_moved_on_both_here_and_on_origin_is_refused(self):
        other = self.publish_main()
        subprocess.run(['git', 'push', '-q', 'origin', 'main:refs/heads/feat/both'], cwd=other, check=True)
        self.git('branch', 'feat/both', 'test')  # Origin's copy has `latest.txt`; this one gets its own commit.
        self.git('switch', '-q', 'feat/both')
        (self.root / 'mine.txt').write_text('mine')
        self.git('add', 'mine.txt')
        self.git('commit', '-qm', 'Mine')
        self.git('switch', '-q', 'test')
        result = self.run_script('--branch', 'feat/both')
        self.assertEqual(result.returncode, 1)
        self.assertIn('have both moved on', result.stderr)
        self.assertFalse((self.root / 'agents.log').exists())

    def test_a_new_branch_needs_its_target_on_origin_and_a_reachable_origin(self):
        result = self.run_script('--branch', 'feat/new')
        self.assertEqual(result.returncode, 1)
        self.assertIn('pull request target main is not on origin', result.stderr)
        self.git('remote', 'set-url', 'origin', str(self.origin) + '-missing')
        result = self.run_script('--branch', 'feat/new')
        self.assertEqual(result.returncode, 1)
        self.assertIn('could not read origin', result.stderr)
        self.assertEqual(self.git('branch', '--list', 'feat/new'), '')

    def test_the_branch_cannot_also_be_the_pull_request_target(self):
        result = self.run_script('--branch', 'test', '--pr-base', 'test')
        self.assertEqual(result.returncode, 1)
        self.assertIn('is the pull request target too', result.stderr)

    def test_a_branch_checked_out_elsewhere_is_refused_until_that_folder_moves_off_it(self):
        self.assertEqual(self.run_script('--only', '209').returncode, 0)
        subprocess.run(['git', 'worktree', 'remove', '--force', str(self.checkout())], cwd=self.root, check=True)
        self.git('switch', '-q', 'test')  # As an epic from before epic worktrees would have it.
        env = dict(self.env, ISSUES=json.dumps(self.issues), MODE='success')
        result = subprocess.run(self.argv('--resume', '--no-epic-review'), cwd=self.root, env=env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 1)
        self.assertIn('test is checked out in', result.stderr)
        self.assertIn('git switch', result.stderr)
        self.assertEqual(len(self.calls()), 1)
        self.git('switch', '-q', '--detach')
        result = self.run_script('--resume', '--no-epic-review')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.state()['209']['status'], 'done')
        self.assertEqual(self.state()['210']['status'], 'done')
        self.assertEqual(len(self.calls()), 2)

    def test_a_ticket_in_progress_before_the_upgrade_continues_in_its_own_worktree(self):
        self.assertEqual(self.run_script(mode='cap').returncode, 1)
        subprocess.run(['git', 'worktree', 'remove', '--force', str(self.checkout())], cwd=self.root, check=True)
        self.git('switch', '-q', 'test')
        refused = subprocess.run(self.argv('--resume'), cwd=self.root, capture_output=True, text=True,
                                 env=dict(self.env, ISSUES=json.dumps(self.issues), MODE='cap'))
        self.assertIn('checked out in', refused.stderr)
        self.git('switch', '-q', '--detach')
        result = self.run_script('--resume', '--no-epic-review')
        self.assertEqual(result.returncode, 0, result.stderr)
        resumed = self.calls()[1]
        self.assertEqual(resumed[resumed.index('--resume')+1], 'ticket-session')

    def test_the_epic_worktree_goes_when_the_run_succeeds(self):
        tree = self.root / '.scratch/epics/207'
        self.assertEqual(self.run_script().returncode, 0)
        self.assertFalse(tree.exists())
        self.assertEqual(self.git('branch', '--list', 'test'), '* test')  # The branch itself stays.
        (self.root / '.scratch/run-tickets-commandcode/207/state.json').read_text()
        self.assertEqual(self.run_script('--epic-only').returncode, 0)  # A later run recreates it, and frees it again.
        self.assertFalse(tree.exists())
        self.assertEqual(len(self.calls()), 6)

    def test_the_epic_worktree_also_goes_after_a_passing_run_without_a_ship(self):
        self.assertEqual(self.run_script('--no-ship').returncode, 0)
        self.assertFalse((self.root / '.scratch/epics/207').exists())
        self.assertIsNone(self.remote_head())

    def test_the_epic_worktree_stays_for_only_and_for_failure(self):
        tree = self.root / '.scratch/epics/207'
        self.assertEqual(self.run_script('--only', '209').returncode, 0)
        self.assertTrue(tree.is_dir())
        self.assertEqual(self.run_script('--only', '210', mode='cap').returncode, 1)
        self.assertTrue(tree.is_dir())

    def test_the_epic_worktree_stays_while_it_holds_uncommitted_changes(self):
        self.configure(gate=['true'], verify=['touch "$ROOT/.scratch/epics/207/stray.txt"'])
        result = self.run_script('--no-ship')
        self.assertEqual(self.state()['_verify']['status'], 'pass', result.stderr + result.stdout)
        self.assertIn('has uncommitted changes; left in place', result.stdout)
        self.assertTrue((self.root / '.scratch/epics/207/stray.txt').exists())

    def test_the_epic_worktree_installs_when_its_lockfile_differs_from_the_folder_it_cloned_from(self):
        (self.root / 'deps.lock').write_text('branch\n')
        self.git('add', 'deps.lock')
        self.configure(lockfiles=['deps.lock'], install='echo installed > installed.txt', gate=['true'])
        with (self.root / '.gitignore').open('a') as out:
            out.write('installed.txt\n')
        self.git('add', '.gitignore')
        self.git('commit', '-qm', 'Lockfile')
        self.free_main_folder()
        (self.root / 'deps.lock').write_text('another branch\n')
        self.assertEqual(self.run_script('--only', '209').returncode, 0)
        self.assertTrue((self.root / '.scratch/epics/207/installed.txt').exists())

    def test_two_epics_run_at_once_in_one_checkout(self):
        def other_epic(env):
            issues = [{"number": 509, "title": "Other", "body": "Parent #507", "state": "OPEN"}]
            return subprocess.Popen([str(RUNNER / 'bin/ticket-runner'), '507', '--branch', 'feat/other', '--no-epic-review',
                                     '--pr-base', 'test'], cwd=self.root, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                    text=True, env=dict(env, ISSUES=json.dumps(issues), MODE='success'))
        self.git('push', '-q', 'origin', 'test')
        self.free_main_folder()
        env = dict(self.env, **self.first_run_env(), ISSUES=json.dumps(self.issues), MODE='success', DISCOVERY_DELAY='1')
        first = subprocess.Popen(self.argv('--no-epic-review', '--branch', 'feat/one', '--pr-base', 'test'), cwd=self.root,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)
        second = other_epic(env)
        self.addCleanup(lambda: [p.kill() for p in (first, second) if p.poll() is None])
        for runner in (first, second):
            _, errors = runner.communicate(timeout=60)
            self.assertEqual(runner.returncode, 0, errors)
        self.assertEqual(self.show('feat/one', 'work.txt').returncode, 0)
        self.assertEqual(self.show('feat/other', 'work.txt').returncode, 0)
        self.assertEqual(self.git('rev-parse', 'feat/one~2'), self.git('rev-parse', 'test'))
        self.assertEqual(self.git('rev-parse', 'feat/other~1'), self.git('rev-parse', 'test'))

    def test_an_older_runner_in_this_checkout_is_refused_until_it_ends(self):
        import fcntl
        lock = self.root / '.scratch/run-tickets-commandcode/.lock'
        lock.parent.mkdir(parents=True)
        (self.root / '.scratch/.gitignore').write_text('*\n')
        with lock.open('a') as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            result = self.run_script('--no-epic-review')
        self.assertEqual(result.returncode, 1)
        self.assertIn('An older ticket runner is active', result.stderr)
        self.assertFalse((self.root / 'agents.log').exists())
        self.assertEqual(self.run_script('--no-epic-review').returncode, 0)

    def test_a_running_epic_keeps_an_older_runner_out(self):
        import fcntl, time
        env = dict(self.env, **self.first_run_env(), ISSUES=json.dumps(self.issues), MODE='success', DISCOVERY_DELAY='1')
        self.free_main_folder()
        runner = subprocess.Popen(self.argv('--no-epic-review'), cwd=self.root, env=env,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(lambda: runner.kill() if runner.poll() is None else None)
        deadline = time.monotonic() + 5
        while not (self.root / 'discovery.log').exists() and time.monotonic() < deadline:
            time.sleep(.02)
        with (self.root / '.scratch/run-tickets-commandcode/.lock').open('a') as held:
            with self.assertRaises(BlockingIOError):
                fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        runner.communicate(timeout=30)

    def test_a_runner_made_worktree_is_not_a_place_to_run_from(self):
        self.assertEqual(self.run_script('--only', '209').returncode, 0)
        result = subprocess.run(self.argv('--only', '210'), cwd=self.checkout(), capture_output=True, text=True,
                                env=dict(self.env, ISSUES=json.dumps(self.issues), MODE='success'))
        self.assertEqual(result.returncode, 1)
        self.assertIn("run this from the project's own folder", result.stderr)

    # ── GitHub sync ──────────────────────────────────────────────────────

    def edits(self, n, since=0):
        return [c for c in self.gh_calls()[since:] if c[:3] == ['issue', 'edit', str(n)]]

    def outage(self, name='gh-down'):
        (self.root / name).write_text('')
        self.env.update(TICKET_RUNNER_POLL_SECONDS='0.05', TICKET_RUNNER_FLUSH_SECONDS='0.3')

    def test_labels_follow_each_tickets_status(self):
        self.assertEqual(self.run_script().returncode, 0)
        self.assertEqual((self.labels(209), self.labels(210)), (['agent-done'], ['agent-done']))
        self.setUp()
        self.assertEqual(self.run_script(mode='human').returncode, 1)
        self.assertEqual(self.labels(209), ['needs-human'])
        self.setUp()
        self.assertEqual(self.run_script(mode='cap').returncode, 1)
        self.assertEqual(self.labels(209), ['ready-for-agent'])

    def test_a_github_outage_never_holds_up_the_work_and_the_next_run_catches_up(self):
        self.outage()
        result = self.run_script(mode='dispute')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.state()['_ship']['status'], 'pr-open')
        self.assertIn('Could not reach GitHub', result.stderr)
        self.assertEqual(result.stderr.count('Could not reach GitHub'), 1)  # Said once per outage, not per retry.
        self.assertIn('Not on GitHub yet', result.stderr)
        self.assertEqual(self.labels(209), [])
        self.assertNotIn('closed', self.state()['_review'])
        (self.root / 'gh-down').unlink()
        before = len(self.gh_calls())
        result = self.run_script('--epic-only')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('Not on GitHub yet', result.stderr)
        self.assertEqual((self.labels(209), self.labels(210)), (['agent-done'], ['agent-done']))
        # Only the current status is ever sent, not the steps it missed.
        self.assertEqual(len(self.edits(209, before)), 1)
        self.assertEqual(self.edits(209, before)[0][4], 'agent-done')
        self.assertEqual(sorted(self.state()['_review']['closed']), [209, 210])
        self.assertEqual(len([c for c in self.gh_calls()[before:] if c[:2] == ['issue', 'comment']]), 1)  # findings

    def test_an_update_recovers_during_the_run_once_github_is_back(self):
        self.outage()
        self.env.update(TICKET_RUNNER_FLUSH_SECONDS='60')
        env = dict(self.env, **self.first_run_env(), ISSUES=json.dumps(self.issues), MODE='success')
        self.free_main_folder()
        runner = subprocess.Popen(self.argv('--no-epic-review'), cwd=self.root, env=env, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, text=True)
        self.addCleanup(lambda: runner.kill() if runner.poll() is None else None)
        import time
        state = self.root / '.scratch/run-tickets-commandcode/207/state.json'
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            data = json.loads(state.read_text()) if state.exists() else {}
            if data.get('210', {}).get('status') == 'done':
                break
            time.sleep(.05)
        self.assertEqual(self.labels(209), [])
        (self.root / 'gh-down').unlink()
        _, errors = runner.communicate(timeout=30)
        self.assertEqual(runner.returncode, 0, errors)
        self.assertEqual(self.labels(209), ['agent-done'])
        self.assertIn('reachable again', _)

    def test_a_real_github_error_is_reported_once_and_not_retried(self):
        self.outage('gh-denied')
        result = self.run_script('--no-epic-review')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr.count('could not label #209'), 1)
        self.assertIn('HTTP 403', result.stderr)
        self.assertNotIn('Could not reach GitHub', result.stderr)
        self.assertNotIn('Not on GitHub yet', result.stderr)

    def test_a_persons_label_edit_is_never_undone(self):
        self.assertEqual(self.run_script().returncode, 0)
        board = self.board()
        board['issues']['209'] = []
        (self.root / 'labels.json').write_text(json.dumps(board))
        before = len(self.gh_calls())
        self.assertEqual(self.run_script('--epic-only').returncode, 0)
        self.assertEqual(self.edits(209, before), [])
        self.assertEqual(self.labels(209), [])

    def test_a_missing_label_being_added_is_created_and_one_being_removed_is_not(self):
        self.env['LABELS_MUST_EXIST'] = '1'
        (self.root / 'labels.json').write_text(json.dumps({'known': ['agent-done'], 'issues': {}}))
        result = self.run_script(mode='fix')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.labels(209), ['agent-done'])
        creates = [c for c in self.gh_calls() if c[:2] == ['label', 'create']]
        self.assertEqual(sorted(c[2] for c in creates), ['epic-review-fix', 'in-progress'])
        self.assertTrue(all('--force' not in c and '--color' in c and '--description' in c for c in creates))
        self.assertNotIn('ready-for-agent', self.board()['known'])
        self.assertEqual(self.labels(400), ['epic-review-fix', 'agent-done'])

    def test_a_label_that_cannot_be_created_is_a_real_error(self):
        self.env['LABELS_MUST_EXIST'] = '1'
        gh = (self.bin / 'gh').read_text()
        (self.bin / 'gh').write_text(gh.replace("elif args[:2] == ['label', 'create']:\n",
                                                "elif args[:2] == ['label', 'create']:\n    print('HTTP 403: nope', file=sys.stderr); sys.exit(1)\n"))
        result = self.run_script('--no-epic-review')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr.count('could not label #209'), 1)
        self.assertEqual(self.state()['209']['status'], 'done')

    # ── waiting on a person ──────────────────────────────────────────────

    def waiting_run(self, *args, mode='human-until-answered', **env):
        """A run that really waits, reading labels often so the test is quick."""
        self.env.pop('TICKET_RUNNER_NO_WAIT', None)
        self.env.update(TICKET_RUNNER_POLL_SECONDS='0.05', TICKET_RUNNER_FLUSH_SECONDS='2')
        self.free_main_folder()
        runner = subprocess.Popen(self.argv(*args), cwd=self.root, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                  env={**self.env, **self.first_run_env(), 'ISSUES': json.dumps(self.issues), 'MODE': mode, **env})
        self.addCleanup(lambda: runner.kill() if runner.poll() is None else None)
        return runner

    def until(self, condition, what, runner=None):
        import time
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            try:
                if condition():
                    return
            except (OSError, KeyError, ValueError, IndexError):
                pass  # state.json or the board between writes
            self.assertTrue(runner is None or runner.poll() is None, f'the run ended while waiting for {what}')
            time.sleep(.02)
        self.fail(f'timed out waiting for {what}')

    def until_waiting(self, runner, n=209):
        self.until(lambda: self.labels(n) == ['needs-human'], f'#{n} to show needs-human', runner)

    @staticmethod
    def pause():
        __import__('time').sleep(.4)

    def test_removing_the_label_continues_a_waiting_ticket_without_a_rerun(self):
        runner = self.waiting_run('--no-epic-review')
        self.until_waiting(runner)
        __import__('time').sleep(1.5)  # The scheduler looks about twice a second, and says what it waits on.
        self.assertIsNone(runner.poll())
        self.assertEqual(len(self.calls()), 1)  # Its dependent stays held, and nothing is asked again.
        (self.root / 'answered').write_text('')
        self.unlabel(209)
        out, errors = runner.communicate(timeout=30)
        self.assertEqual(runner.returncode, 0, errors)
        self.assertIn('#209 unblocked; continuing it', out)
        self.assertIn('Waiting on you', out)
        self.assertIn('Remove needs-human from #209 to continue', out)
        resumed = self.calls()[1]
        self.assertEqual(resumed[resumed.index('--resume')+1], 'ticket-session')
        self.assertIn('You stopped earlier to ask a human', self.prompt(resumed))
        state = self.state()
        self.assertEqual((state['209']['status'], state['210']['status']), ('done', 'done'))
        self.assertNotIn('unblocked', state['209'])
        self.assertEqual(self.labels(209), ['agent-done'])

    def test_a_ticket_that_gets_stuck_again_waits_again(self):
        runner = self.waiting_run('--no-epic-review')
        self.until_waiting(runner)
        self.unlabel(209)  # Still no answer: the agent asks again, and the label has to go back on.
        self.until(lambda: len(self.calls()) == 2 and self.labels(209) == ['needs-human'], 'the second wait', runner)
        self.pause()
        self.assertEqual(len(self.calls()), 2)
        (self.root / 'answered').write_text('')
        self.unlabel(209)
        _, errors = runner.communicate(timeout=30)
        self.assertEqual(runner.returncode, 0, errors)

    def test_other_tickets_keep_running_while_one_waits(self):
        self.issues[1]['body'] = 'Parent #207'
        runner = self.waiting_run('--no-epic-review')
        self.until(lambda: self.state()['210']['status'] == 'done', '#210 to finish', runner)
        self.assertEqual(self.state()['209']['status'], 'awaiting-human')
        self.until_waiting(runner)
        (self.root / 'answered').write_text('')
        self.unlabel(209)
        _, errors = runner.communicate(timeout=30)
        self.assertEqual(runner.returncode, 0, errors)

    def test_only_runs_wait_too_and_leave_the_other_tickets_alone(self):
        runner = self.waiting_run('--only', '209')
        self.until_waiting(runner)
        (self.root / 'answered').write_text('')
        self.unlabel(209)
        _, errors = runner.communicate(timeout=30)
        self.assertEqual(runner.returncode, 0, errors)
        self.assertNotIn('210', self.state())

    def test_the_reminder_repeats_while_nothing_changes(self):
        runner = self.waiting_run('--no-epic-review', TICKET_RUNNER_REMIND_SECONDS='0.05')
        self.until_waiting(runner)
        __import__('time').sleep(1.5)  # The scheduler looks about twice a second.
        (self.root / 'answered').write_text('')
        self.unlabel(209)
        out, _ = runner.communicate(timeout=30)
        self.assertGreater(out.count('Waiting on you'), 1)

    def test_an_unreadable_issue_never_counts_as_unblocked(self):
        runner = self.waiting_run('--no-epic-review')
        self.until_waiting(runner)
        (self.root / 'gh-down').write_text('')
        (self.root / 'answered').write_text('')
        self.unlabel(209)
        self.pause()
        self.assertEqual(len(self.calls()), 1)
        (self.root / 'gh-down').unlink()
        _, errors = runner.communicate(timeout=30)
        self.assertEqual(runner.returncode, 0, errors)
        self.assertEqual(len(self.calls()), 3)

    def test_a_label_github_never_confirmed_does_not_count_as_removed(self):
        (self.root / 'gh-down').write_text('')
        runner = self.waiting_run('--no-epic-review')
        self.until(lambda: self.state()['209']['status'] == 'awaiting-human', '#209 to stop', runner)
        self.pause()
        self.assertEqual(len(self.calls()), 1)
        self.assertEqual(self.labels(209), [])
        (self.root / 'gh-down').unlink()
        self.until_waiting(runner)
        self.pause()
        self.assertEqual(len(self.calls()), 1)
        (self.root / 'answered').write_text('')
        self.unlabel(209)
        out, errors = runner.communicate(timeout=30)
        self.assertEqual(runner.returncode, 0, errors)
        self.assertIn('has not confirmed the needs-human label on #209', out)

    def test_a_label_added_by_hand_counts_once_github_shows_it(self):
        (self.root / 'gh-denied').write_text('')
        runner = self.waiting_run('--no-epic-review')
        self.until(lambda: self.state()['209']['status'] == 'awaiting-human', '#209 to stop', runner)
        self.pause()
        board = self.board()
        board['issues']['209'] = ['needs-human']
        (self.root / 'labels.json').write_text(json.dumps(board))
        self.until(lambda: self.state()['_github']['labels']['209'] == 'needs-human', 'the label to be seen', runner)
        (self.root / 'gh-denied').unlink()
        (self.root / 'answered').write_text('')
        self.unlabel(209)
        _, errors = runner.communicate(timeout=30)
        self.assertEqual(runner.returncode, 0, errors)

    def test_closing_a_waiting_ticket_by_hand_ends_the_wait(self):
        runner = self.waiting_run('--no-epic-review')
        self.until_waiting(runner)
        (self.root / 'issues.json').write_text(json.dumps({'created': [], 'closed': [209]}))
        out, errors = runner.communicate(timeout=30)
        self.assertEqual(runner.returncode, 0, errors)
        self.assertIn('#209 was closed on GitHub', out)
        self.assertEqual(self.state()['210']['status'], 'done')

    def test_a_run_with_nothing_an_unblock_could_change_exits(self):
        runner = self.waiting_run(mode='cap')
        _, errors = runner.communicate(timeout=30)
        self.assertEqual(runner.returncode, 1, errors)
        self.assertEqual(self.state()['209']['status'], 'turn-cap')
        self.assertEqual(self.labels(209), ['ready-for-agent'])

    def test_ctrl_c_while_waiting_exits_and_resume_waits_again_until_the_label_goes(self):
        import signal
        runner = self.waiting_run('--no-epic-review')
        self.until_waiting(runner)
        runner.send_signal(signal.SIGINT)
        runner.communicate(timeout=10)
        self.assertEqual(runner.returncode, 130)
        self.assertEqual(self.state()['209']['status'], 'awaiting-human')
        self.assertTrue((self.root / '.scratch/epics/207').is_dir())
        runner = self.waiting_run('--resume', '--no-epic-review')
        self.pause()
        self.assertIsNone(runner.poll())
        self.assertEqual(len(self.calls()), 1)
        (self.root / 'answered').write_text('')
        self.unlabel(209)
        _, errors = runner.communicate(timeout=30)
        self.assertEqual(runner.returncode, 0, errors)

    def test_resume_follows_the_label_and_resume_only_forces_a_ticket(self):
        self.assertEqual(self.run_script(mode='human-until-answered').returncode, 1)
        self.assertEqual(self.labels(209), ['needs-human'])
        result = self.run_script('--resume', mode='human-until-answered')
        self.assertEqual(result.returncode, 1)
        self.assertEqual(len(self.calls()), 1)
        self.assertIn('--resume --only 209 continues it now', result.stdout)
        (self.root / 'answered').write_text('')
        result = self.run_script('--resume', '--only', '209', mode='human-until-answered')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.state()['209']['status'], 'done')
        self.assertEqual(self.labels(209), ['agent-done'])

    def test_a_label_removed_while_nothing_was_running_still_unblocks(self):
        self.assertEqual(self.run_script(mode='human-until-answered').returncode, 1)
        (self.root / 'answered').write_text('')
        self.unlabel(209)
        result = self.run_script('--resume', '--no-epic-review', mode='human-until-answered')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.state()['210']['status'], 'done')

    def test_a_ticket_stuck_before_the_upgrade_gets_its_label_and_then_waits(self):
        self.assertEqual(self.run_script(mode='human').returncode, 1)
        state = self.state()
        del state['_github']  # As a run from before the sync left it, with the label already cleared by hand.
        (self.root / '.scratch/run-tickets-commandcode/207/state.json').write_text(json.dumps(state))
        self.unlabel(209)
        result = self.run_script('--resume', mode='human')
        self.assertEqual(result.returncode, 1)
        self.assertEqual(len(self.calls()), 1)  # It can never restart by mistake.
        self.assertEqual(self.labels(209), ['needs-human'])

    def test_removing_the_label_from_the_epic_reruns_its_stages(self):
        self.configure(verify=['test -f fixed.txt'])
        runner = self.waiting_run(mode='repair-noop')
        self.until_waiting(runner, 207)
        self.pause()
        self.assertIsNone(runner.poll())
        wt = self.root / '.scratch/worktrees/verify-207'
        (wt / 'fixed.txt').write_text('by hand')
        subprocess.run(['git', 'add', 'fixed.txt'], cwd=wt, check=True)
        subprocess.run(['git', 'commit', '-qm', 'Fix by hand'], cwd=wt, check=True)
        self.unlabel(207)
        out, errors = runner.communicate(timeout=60)
        self.assertEqual(runner.returncode, 0, errors)
        self.assertIn('Epic #207 unblocked', out)
        self.assertEqual(self.state()['_ship']['status'], 'pr-open')
        self.assertNotIn('_hold', self.state())
        self.assertEqual(self.labels(207), [])  # Nothing puts it back.
        self.assertFalse((self.root / '.scratch/epics/207').exists())

    def test_uncommitted_changes_in_the_epic_worktree_keep_an_unblocked_epic_waiting(self):
        self.configure(verify=['test -f fixed.txt'])
        runner = self.waiting_run(mode='repair-noop')
        self.until_waiting(runner, 207)
        stray = self.root / '.scratch/epics/207/stray.txt'
        stray.write_text('uncommitted')
        self.unlabel(207)
        self.until(lambda: 'uncommitted changes' in self.state()['_hold']['reason'] and self.labels(207) == ['needs-human'],
                   'the epic to wait again', runner)
        self.assertEqual(stray.read_text(), 'uncommitted')
        runner.kill()
        runner.communicate()

    def test_epic_only_follows_the_epics_label_and_force_goes_ahead(self):
        self.configure(verify=['test -f fixed.txt'])
        self.assertEqual(self.run_script(mode='repair-noop').returncode, 1)
        before = len(self.calls())
        result = self.run_script('--epic-only', mode='repair-noop')
        self.assertEqual(result.returncode, 1)
        self.assertEqual(len(self.calls()), before)
        self.assertEqual(self.run_script('--force').returncode, 2)
        wt = self.root / '.scratch/worktrees/verify-207'
        (wt / 'fixed.txt').write_text('by hand')
        subprocess.run(['git', 'add', 'fixed.txt'], cwd=wt, check=True)
        subprocess.run(['git', 'commit', '-qm', 'Fix by hand'], cwd=wt, check=True)
        result = self.run_script('--epic-only', '--force')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.labels(207), [])  # The runner clears the label it was told to ignore.

    def test_an_epic_stuck_before_the_upgrade_waits_for_its_label(self):
        self.configure(verify=['test -f fixed.txt'])
        self.assertEqual(self.run_script(mode='repair-noop').returncode, 1)
        state = self.state()
        del state['_hold'], state['_github']
        (self.root / '.scratch/run-tickets-commandcode/207/state.json').write_text(json.dumps(state))
        before = len(self.calls())
        self.assertEqual(self.run_script('--epic-only', mode='repair-noop').returncode, 1)
        self.assertEqual(len(self.calls()), before)
        self.assertEqual(self.labels(207), ['needs-human'])
        self.assertIn('_hold', self.state())

    # ── osmani workflow ──────────────────────────────────────────────────

    def test_osmani_reviews_each_ticket_on_alternating_models_then_posts_deferred_once(self):
        self.plan_osmani()
        result = self.run_osmani()
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = self.calls()
        self.assertEqual(self.kinds(), ['implement', 'ticket review', 'implement', 'ticket review', 'epic review',
                                        'epic review', 'cross', 'launch plan'])
        # Odd #209 gets the second model (glm), even #210 the first (minimax); both review at high.
        self.assertEqual(self.model(calls[1]), 'z-ai/glm-5.3-flash')
        self.assertEqual(self.model(calls[3]), 'minimax/minimax-m3.1-flash')
        self.assertEqual(calls[1][calls[1].index('--effort')+1], 'high')
        implement = self.prompt(calls[0])
        self.assertIn(str(self.skills / 'incremental-implementation' / 'SKILL.md'), implement)
        self.assertIn('Do not review your own work', implement)
        self.assertIn('ASSUMPTIONS', implement)
        for name in ('frontend-ui-engineering', 'observability-and-instrumentation', 'documentation-and-adrs',
                     'deprecation-and-migration', 'ci-cd-and-automation'):
            self.assertIn(str(self.skills / name / 'SKILL.md'), implement)
        self.assertIn('zombie code', implement)
        self.assertIn('outside\nthe files this ticket changes is DEFERRED', self.prompt(calls[1]))
        self.assertIn('old bug in b.ts:2', (self.root / '.scratch/run-tickets-commandcode/207/209/review/round-1/final.txt').read_text())
        self.assertIn('209/review/round-1/final.txt', self.prompt(self.call('epic review')))
        state = self.state()
        self.assertEqual(state['_meta']['workflow'], 'osmani')
        self.assertEqual(state['209']['ticketReview']['status'], 'pass')
        self.assertEqual(state['_review']['status'], 'ship')
        comments = [c for c in self.gh_calls() if c[:2] == ['issue', 'comment']]
        self.assertEqual(len(comments), 1)
        self.assertEqual(comments[0][2], '207')
        self.assertIn('old bug in b.ts:2', (self.root / '.scratch/run-tickets-commandcode/207/review/findings.md').read_text())
        self.assertEqual(self.run_osmani('--epic-only').returncode, 0)
        self.assertEqual(len([c for c in self.gh_calls() if c[:2] == ['issue', 'comment']]), 1)  # Same head: not reposted.

    def test_osmani_blocking_findings_get_one_fix_round_and_the_same_reviewer(self):
        self.plan_osmani()
        result = self.run_osmani(mode='review-fail-once')
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = self.calls()[:4]
        self.assertIn('You are the ticket reviewer', self.prompt(calls[1]))
        fix = calls[2]
        self.assertIn('found blocking problems', self.prompt(fix))
        self.assertEqual(fix[fix.index('--resume')+1], 'ticket-session')
        self.assertEqual(self.model(fix), 'deepseek/deepseek-v4.1-flash')
        self.assertIn('after one fix round', self.prompt(calls[3]))
        self.assertEqual(self.model(calls[3]), self.model(calls[1]))
        self.assertNotIn('--resume', calls[3])  # The re-review is a fresh session.
        self.assertEqual(self.state()['209']['status'], 'done')
        self.assertEqual(self.state()['209']['ticketReview']['round'], 2)

    def test_osmani_re_review_judges_only_the_fix_diff_for_new_findings(self):
        self.plan_osmani()
        result = self.run_osmani(mode='review-fail-once')
        self.assertEqual(result.returncode, 0, result.stderr)
        first, again = self.prompt(self.calls()[1]), self.prompt(self.calls()[3])
        self.assertNotIn('must come from the fix itself', first)
        since = __import__('re').search(r'must come from the fix itself: git diff ([0-9a-f]{40})\.\.HEAD', again)[1]
        # Round one read the implementer's commit; the fix round committed once on top of it.
        reviewed = self.state()['209']['ticketReview']['reviewedHead']
        self.assertEqual(since, self.git('rev-parse', reviewed + '^'))
        self.assertIn('goes under DEFERRED', again)

    def test_osmani_resume_after_a_person_fixes_the_review_re_reviews_their_commits(self):
        self.plan_osmani()
        self.assertEqual(self.run_osmani(mode='review-fail-always').returncode, 1)
        self.unlabel(209)
        result = self.run_osmani('--resume')
        self.assertEqual(result.returncode, 0, result.stderr)
        again = self.prompt(self.calls()[4])
        self.assertIn('You are the ticket reviewer', again)
        self.assertIn('209/review/round-2/final.txt', again)
        self.assertIn("the fix is a person's commits", again)
        self.assertEqual(self.state()['209']['ticketReview']['round'], 3)
        self.assertEqual(self.state()['209']['status'], 'done')

    def test_osmani_still_blocking_after_the_fix_round_holds_dependents(self):
        self.plan_osmani()
        result = self.run_osmani(mode='review-fail-always')
        self.assertEqual(result.returncode, 1)
        state = self.state()
        self.assertEqual(state['209']['status'], 'needs-human')
        self.assertIn('after one fix round', state['209']['reason'])
        self.assertNotIn('210', state)
        self.assertNotIn('_review', state)
        self.assertEqual(len(self.calls()), 4)  # implement, review, fix, re-review

    # ── escalation ───────────────────────────────────────────────────────

    def test_a_stuck_implementer_escalates_once_then_the_ticket_moves_on(self):
        result = self.run_script('--escalate-model', 'claude', mode='human')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.kinds()[:4], ['implement', 'escalate', 'implement', 'escalate'])
        escalation = self.call('escalate', 0)
        self.assertEqual(self.model(escalation), 'claude-sonnet-5-5')
        self.assertNotIn('--resume', escalation)
        prompt = self.prompt(escalation)
        self.assertIn('You are taking over issue #209', prompt)
        self.assertIn('ended status=NEEDS_HUMAN', prompt)
        self.assertIn('207/209/final.txt', prompt)
        self.assertIn('manual checks included', prompt)
        record = self.state()['209']
        self.assertEqual(record['status'], 'done')
        self.assertEqual(record['escalation']['implement']['status'], 'reported')
        self.assertNotIn('escalating', record)

    def test_escalation_is_off_by_default_on_commandcode(self):
        result = self.run_script(mode='human')
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.kinds(), ['implement'])
        self.assertEqual(self.state()['209']['status'], 'awaiting-human')

    def test_an_escalation_that_needs_a_decision_awaits_a_human(self):
        result = self.run_script('--escalate-model', 'claude', mode='escalate-human')
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.kinds(), ['implement', 'escalate'])
        record = self.state()['209']
        self.assertEqual(record['status'], 'awaiting-human')
        self.assertIn('escalate/implement/final.txt', record['reason'])
        self.assertNotIn('210', self.state())

    def test_an_interrupted_escalation_resumes_its_own_session(self):
        result = self.run_script('--escalate-model', 'claude', mode='escalate-cap')
        self.assertEqual(result.returncode, 1)
        record = self.state()['209']
        self.assertEqual((record['status'], record['phase']), ('turn-cap', 'escalate'))
        self.run_script('--resume', '--escalate-model', 'claude', mode='escalate-cap')
        resumed = self.call('escalate', 1)
        self.assertEqual(resumed[resumed.index('--resume')+1], 'escalate-session')
        self.assertEqual(self.kinds()[:3], ['implement', 'escalate', 'escalate'])
        self.assertEqual(self.state()['209']['status'], 'done')
        self.assertEqual(self.state()['209']['sessionId'], 'ticket-session')  # The implementer's session survives.

    def test_osmani_review_still_blocking_after_the_fix_round_escalates_then_re_reviews(self):
        self.plan_osmani()
        result = self.run_osmani('--escalate-model', 'claude', mode='review-fail-until-escalated')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.kinds()[:6], ['implement', 'ticket review', 'fix', 'ticket review', 'escalate',
                                            'ticket review'])
        folder = '.scratch/run-tickets-commandcode/207/209'
        self.assertIn(f'{folder}/review/round-2/final.txt', self.prompt(self.call('escalate', 0)))
        third = self.prompt(self.calls()[5])
        self.assertIn(f'{folder}/review/round-2/final.txt', third)
        self.assertIn(f'{folder}/escalate/review/final.txt', third)
        self.assertEqual(self.model(self.calls()[5]), self.model(self.calls()[1]))
        record = self.state()['209']
        self.assertEqual((record['status'], record['ticketReview']['round']), ('done', 3))

    def test_osmani_still_blocking_after_an_escalation_needs_a_human(self):
        self.plan_osmani()
        result = self.run_osmani('--escalate-model', 'claude', mode='review-fail-always')
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.kinds(), ['implement', 'ticket review', 'fix', 'ticket review', 'escalate', 'ticket review'])
        self.assertIn('after one fix round and an escalation', self.state()['209']['reason'])

    def test_app_verification_guide_reaches_every_working_prompt(self):
        self.plan_osmani()
        (self.root / 'docs').mkdir()
        (self.root / 'docs/app.md').write_text('Use the emulator.\n')
        self.git('add', 'docs/app.md')
        self.configure(appVerification='docs/app.md')
        result = self.run_osmani('--escalate-model', 'claude', mode='review-fail-until-escalated')
        self.assertEqual(result.returncode, 0, result.stderr)
        for kind in ('implement', 'escalate'):
            self.assertIn('docs/app.md says how to run the app', self.prompt(self.call(kind, 0)))
        self.assertNotIn('docs/app.md', self.prompt(self.call('ticket review', 0)))
        self.configure(appVerification='docs/missing.md')
        result = self.run_osmani('--dry-run')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('appVerification docs/missing.md does not exist', result.stdout + result.stderr)

    def test_osmani_interrupted_ticket_review_resumes_its_own_session(self):
        self.plan_osmani()
        result = self.run_osmani(mode='review-cap')
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.state()['209']['status'], 'turn-cap')
        self.assertEqual(self.state()['209']['phase'], 'review')
        result = self.run_osmani('--resume')
        self.assertEqual(result.returncode, 0, result.stderr)
        resumed = self.calls()[2]
        self.assertIn('You are the ticket reviewer', self.prompt(resumed))
        self.assertEqual(resumed[resumed.index('--resume')+1], 'ticket-review-session')
        self.assertEqual(self.model(resumed), self.model(self.calls()[1]))
        self.assertEqual(self.state()['209']['sessionId'], 'ticket-session')  # The implementer's session survives.

    def test_osmani_missing_ticket_review_verdict_asks_the_session_once_then_proceeds(self):
        self.plan_osmani()
        result = self.run_osmani(mode='review-missing-once')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.kinds()[:3], ['implement', 'ticket review', 'verdict nudge'])
        nudge = self.calls()[2]
        self.assertEqual(nudge[nudge.index('--resume')+1], 'ticket-review-session')
        self.assertEqual(self.model(nudge), self.model(self.calls()[1]))
        self.assertEqual(self.state()['209']['ticketReview']['status'], 'pass')
        self.assertEqual(self.state()['209']['status'], 'done')
        self.assertIn('## BLOCKING', (self.root / '.scratch/run-tickets-commandcode/207/209/review/round-1/final.txt').read_text())

    def test_osmani_missing_ticket_review_verdict_twice_needs_a_human(self):
        self.plan_osmani()
        result = self.run_osmani(mode='review-missing')
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.state()['209']['status'], 'needs-human')
        self.assertIn('gave no verdict', self.state()['209']['reason'])
        self.assertEqual(self.kinds(), ['implement', 'ticket review', 'verdict nudge'])

    def test_osmani_ticket_review_must_stay_read_only(self):
        self.plan_osmani()
        result = self.run_osmani(mode='review-edit')
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.state()['209']['status'], 'needs-human')
        self.assertIn('read-only', self.state()['209']['reason'])

    def test_osmani_plan_check_refuses_before_any_agent(self):
        self.issues[0]["body"] = "## Parent\n#207\n\n## Acceptance criteria\n- [ ] It works\n"
        self.issues[1]["body"] = planned("Second slice") + "\n**Dependencies:** Task 1\n"
        dry = self.run_osmani('--dry-run')
        self.assertEqual(dry.returncode, 1)
        self.assertIn('#209 has no `## Verification` section', dry.stderr)
        self.assertIn('#210 names dependencies without issue numbers', dry.stderr)
        self.assertFalse((self.root / '.scratch').exists())
        result = self.run_osmani()
        self.assertEqual(result.returncode, 1)
        self.assertIn('plan check refused', result.stderr)
        self.assertFalse((self.root / 'agents.log').exists())
        self.assertEqual(self.run_osmani('--dry-run', '--skip-plan-check').returncode, 0)

    def test_osmani_plan_check_catches_a_dependency_missing_from_blocked_by(self):
        self.plan_osmani()
        self.issues[1]["body"] = planned("Second slice") + "\nThis depends on #209.\n"
        result = self.run_osmani('--dry-run')
        self.assertEqual(result.returncode, 1)
        self.assertIn('#210 depends on #209 without a Blocked by entry', result.stderr)

    def test_osmani_refuses_while_a_linked_reference_is_missing(self):
        self.plan_osmani()
        (self.root / "references" / "definition-of-done.md").unlink()
        result = self.run_osmani()
        self.assertEqual(result.returncode, 1)
        self.assertIn('definition-of-done.md (linked from', result.stderr)
        self.assertIn('sparse-checkout set references', result.stderr)
        self.assertFalse((self.root / 'agents.log').exists())

    def test_osmani_refuses_while_a_new_implementer_skill_is_missing(self):
        self.plan_osmani()
        shutil.rmtree(self.skills / "deprecation-and-migration")
        result = self.run_osmani('--dry-run')
        self.assertEqual(result.returncode, 1)
        self.assertIn('deprecation-and-migration/SKILL.md', result.stderr)

    def test_workflow_switch_is_refused_while_a_ticket_is_part_way(self):
        self.plan_osmani()
        self.assertEqual(self.run_script(mode='human').returncode, 1)
        result = self.run_osmani('--resume')
        self.assertEqual(result.returncode, 1)
        self.assertIn('runs the pocock workflow and #209 is part-way through', result.stderr)
        self.assertEqual(self.state()['_meta']['workflow'], 'pocock')

    def test_workflow_switch_is_allowed_once_nothing_is_part_way(self):
        self.plan_osmani()
        self.assertEqual(self.run_script().returncode, 0)
        result = self.run_osmani('--epic-only')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.state()['_meta']['workflow'], 'osmani')
        self.assertEqual(self.kinds().count('epic review'), 4)  # A SHIP under pocock does not hold for osmani.


    # ── project config + generic prompts ─────────────────────────────────

    def test_config_refuses_unknown_keys_bad_types_and_unsafe_paths(self):
        for config, expected in [({"gat": ["true"]}, "unknown key(s) gat"),
                                 ({"gate": "npm test"}, "gate must be a list of shell commands"),
                                 ({"mergeMethod": "fast"}, "mergeMethod must be one of merge, squash, rebase"),
                                 ({"linkFiles": ["../secrets"]}, "linkFiles must be a list of relative paths"),
                                 ({"readyTimeout": 0}, "readyTimeout must be a positive integer"),
                                 ({"serve": "npm start"}, "serve needs a ready command"),
                                 ({"browser": True}, "browser needs serve")]:
            with self.subTest(config=config):
                self.configure(commit=False, **config)
                result = self.run_script('--dry-run')
                self.assertEqual(result.returncode, 1)
                self.assertIn(expected, result.stderr)
                self.assertFalse((self.root / 'agents.log').exists())

    def test_config_provisions_dependency_dirs_and_link_files(self):
        (self.root / "deps").mkdir()
        (self.root / "deps/lib.txt").write_text("lib")
        (self.root / "local.cfg").write_text("secret=1")
        with (self.root / ".gitignore").open("a") as f:
            f.write("deps/\nlocal.cfg\nprobe.jsonl\n")
        self.git("add", ".gitignore")
        self.configure(dependencyDirs=["deps"], linkFiles=["local.cfg"])
        self.env["PROBE"] = str(self.root / "probe.jsonl")
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stderr)
        probes = [json.loads(line) for line in (self.root / "probe.jsonl").read_text().splitlines()]
        self.assertEqual(probes, [{'link': True, 'deps': True}] * 2)

    def test_a_linked_directory_is_linked_but_not_snapshotted(self):
        (self.root / "shared").mkdir()
        (self.root / "shared/notes.md").write_text("notes")
        with (self.root / ".gitignore").open("a") as f:
            f.write("/shared\n")
        self.git("add", ".gitignore")
        self.configure(linkFiles=["shared/"])
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("Is a directory", result.stderr)

    def test_agent_changing_the_config_stops_the_run(self):
        self.configure(gate=["true"])
        result = self.run_script(mode='edit-config')
        self.assertEqual(result.returncode, 1)
        self.assertIn('Agent modified', result.stderr)
        self.assertIn('ticket-runner.json', result.stderr)

    def test_ticket_touching_the_config_is_not_integrated(self):
        self.configure(gate=["true"])
        result = self.run_script(mode='commit-config')
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.state()['209']['status'], 'needs-human')
        self.assertIn('protected files (.agents/ticket-runner.json)', self.state()['209']['reason'])

    def test_prompts_are_project_agnostic_and_point_at_agents_md(self):
        self.plan_osmani()
        self.assertEqual(self.run_osmani().returncode, 0)
        prompts = [self.prompt(c) for c in self.calls()]
        for prompt in prompts:
            for word in ('BVN', 'bureau', 'statement', 'Mongo', '/v1', 'model-governance', 'PebbleScore'):
                self.assertNotIn(word, prompt)
        self.assertIn('AGENTS.md has no `## Ticket Runner` section, so use general judgement', prompts[0])
        (self.root / "AGENTS.md").write_text("# Agents\n\n## Ticket Runner\n- Personal data: emails\n")
        self.git("commit", "-qam", "Runner notes")
        self.issues.append({"number": 211, "title": "Third", "body": planned("Third slice"), "state": "OPEN"})
        self.assertEqual(self.run_osmani().returncode, 0)
        self.assertIn('The `## Ticket Runner` section of AGENTS.md lists', self.prompt(self.call('implement')))


    # ── verify stage ─────────────────────────────────────────────────────

    def test_successful_integration_gate_cannot_change_tested_commit(self):
        self.configure(gate=['echo changed >> README.md; git add README.md; git commit -qm gate-change'])
        result = self.run_script('--no-epic-review')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Integration gate changed HEAD', result.stderr)
        self.assertEqual((self.root / 'README.md').read_text(), 'Project\n')
        self.assertNotEqual(self.state()['209']['status'], 'done')

    def test_failed_verify_gate_preserves_new_files_and_refuses_resume(self):
        self.configure(verify=['test -f fixed.txt'], gate=['echo unintended > stray-source.py; false'])
        self.env['GATE_CMDS'] = 'true'
        self.assertEqual(self.run_script('--no-verify', '--no-epic-review').returncode, 0)
        self.env.pop('GATE_CMDS')
        self.assertNotEqual(self.run_script('--epic-only', '--no-ship').returncode, 0)
        self.assertEqual(self.state()['_verify']['unexpectedUntracked'], ['stray-source.py'])
        self.assertNotEqual(self.run_script('--epic-only', '--force', '--no-ship').returncode, 0)
        self.assertTrue((self.root / '.scratch/worktrees/verify-207/stray-source.py').exists())
        self.assertIn('unexpected uncommitted files remain', self.state()['_verify']['reason'])

    def test_human_commits_in_kept_verify_worktree_require_gate(self):
        self.serve()
        config = json.loads((self.root / '.agents/ticket-runner.json').read_text())
        config['gate'] = ['false']
        self.configure(**config)
        self.env['GATE_CMDS'] = 'true'
        self.assertEqual(self.run_script('--no-verify', '--no-epic-review').returncode, 0)
        self.env.pop('GATE_CMDS')
        self.assertNotEqual(self.run_script('--epic-only', '--force', '--no-ship', mode='verifier-missing').returncode, 0)
        wt = self.root / '.scratch/worktrees/verify-207'
        with (wt / 'README.md').open('a') as out: out.write('human fix\n')
        subprocess.run(['git', 'add', 'README.md'], cwd=wt, check=True)
        subprocess.run(['git', 'commit', '-qm', 'Human fix'], cwd=wt, check=True)
        result = self.run_script('--epic-only', '--force', '--no-ship')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('gate fails', self.state()['_verify']['reason'])
        self.assertEqual((self.root / 'README.md').read_text(), 'Project\n')

    def test_existing_verify_worktree_link_tampering_is_not_repaired_silently(self):
        with (self.root / '.gitignore').open('a') as out: out.write('.env\n')
        (self.root / '.env').write_text('PRIVATE=value')
        self.git('add', '.gitignore'); self.git('commit', '-qm', 'Ignore local env')
        self.configure(verify=['false'])
        self.assertNotEqual(self.run_script('--no-ship').returncode, 0)
        link = self.root / '.scratch/worktrees/verify-207/.env'
        link.unlink(); link.write_text('tampered')
        self.assertNotEqual(self.run_script('--epic-only', '--force', '--no-ship').returncode, 0)
        self.assertEqual(link.read_text(), 'tampered')
        self.assertIn('no longer links', self.state()['_verify']['reason'])

    def test_cached_pull_request_on_different_commit_is_rejected(self):
        self.assertEqual(self.run_script().returncode, 0)
        prs = self.prs(); prs[0]['oid'] = '0' * 40
        (self.root / 'prs.json').write_text(json.dumps(prs))
        self.assertNotEqual(self.run_script('--epic-only').returncode, 0)
        self.assertIn('no longer matches', self.state()['_ship']['reason'])

    def test_parallel_independent_tickets_rebase_and_gate_before_integrating(self):
        self.issues[1]['body'] = 'Parent #207'
        result = self.run_script('--jobs', '2', '--no-epic-review', mode='parallel')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('rebasing onto', result.stdout)
        self.assertEqual((self.root / 'ticket-209.txt').read_text(), '209')
        self.assertEqual((self.root / 'ticket-210.txt').read_text(), '210')
        self.assertEqual([self.state()[str(n)]['status'] for n in (209, 210)], ['done', 'done'])
        logs = list((self.root / '.scratch/run-tickets-commandcode/207').glob('*/gate-*.log'))
        self.assertEqual(len(logs), 2)

    def test_parallel_conflict_repair_preserves_both_slices_and_runs_gate(self):
        self.issues[1]['body'] = 'Parent #207'
        result = self.run_script('--jobs', '2', '--no-epic-review', mode='parallel-conflict')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('rebase conflicted', result.stdout)
        self.assertEqual((self.root / 'shared.txt').read_text(), '209 and 210\n')
        self.assertEqual(len(self.calls()), 3)
        self.assertEqual([self.state()[str(n)]['status'] for n in (209, 210)], ['done', 'done'])

    def test_checkout_lock_precedes_discovery_and_state_snapshot(self):
        env = dict(self.env, **self.first_run_env(), ISSUES=json.dumps(self.issues), MODE='success', DISCOVERY_DELAY='1')
        self.free_main_folder()
        slow = subprocess.Popen(self.argv('--no-epic-review'),
                                cwd=self.root, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(lambda: slow.kill() if slow.poll() is None else None)
        import time
        deadline = time.monotonic() + 5
        while not (self.root / 'discovery.log').exists() and time.monotonic() < deadline:
            time.sleep(.02)
        fast = subprocess.run(self.argv('--no-epic-review'), cwd=self.root, env=env, capture_output=True, text=True)
        self.assertNotEqual(fast.returncode, 0)
        self.assertIn('Another ticket runner is active', fast.stderr)
        _, errors = slow.communicate(timeout=20)
        self.assertEqual(slow.returncode, 0, errors)
        self.assertEqual(self.kinds(), ['implement', 'implement'])

    def test_interrupt_during_verification_stops_shell_and_descendants(self):
        self.configure(verify=['echo $$ > command.pid; sleep 60'])
        env = dict(self.env, **self.first_run_env(), ISSUES=json.dumps(self.issues), MODE='success')
        self.free_main_folder()
        runner = subprocess.Popen(self.argv('--no-ship'),
                                  cwd=self.root, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(lambda: runner.kill() if runner.poll() is None else None)
        import signal, time
        marker = self.root / '.scratch/worktrees/verify-207/command.pid'
        deadline = time.monotonic() + 15
        while not (marker.exists() and marker.read_text().strip()) and time.monotonic() < deadline:
            time.sleep(.02)
        self.assertTrue(marker.exists())
        child = int(marker.read_text())
        runner.send_signal(signal.SIGINT)
        runner.communicate(timeout=30)
        self.assertEqual(runner.returncode, 130)
        with self.assertRaises(ProcessLookupError): os.kill(child, 0)

    def test_verify_commands_cannot_discard_new_unignored_files(self):
        self.configure(verify=['echo new > new-uncommitted.txt'])
        result = self.run_script('--no-ship')
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue((self.root / '.scratch/worktrees/verify-207/new-uncommitted.txt').exists())
        self.assertEqual(self.state()['_verify']['status'], 'needs-human')
        self.assertNotEqual(self.run_script('--epic-only', '--force', '--no-ship').returncode, 0)
        self.assertTrue((self.root / '.scratch/worktrees/verify-207/new-uncommitted.txt').exists())

    def test_verify_commands_cannot_mutate_tracked_code(self):
        self.configure(verify=["echo changed >> README.md"])
        result = self.run_script('--no-ship')
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.state()['_verify']['status'], 'needs-human')
        self.assertTrue((self.root / '.scratch/worktrees/verify-207/README.md').read_text().endswith('changed\n'))
        self.assertEqual((self.root / 'README.md').read_text(), 'Project\n')

    def test_failed_verify_repair_gate_is_retried_on_resume(self):
        self.configure(verify=["test -f fixed.txt"], gate=["false"])
        # Finish tickets with a working gate before testing the verify repair gate.
        self.env['GATE_CMDS'] = 'true'
        self.assertEqual(self.run_script('--no-verify', '--no-epic-review').returncode, 0)
        self.env.pop('GATE_CMDS')
        self.assertNotEqual(self.run_script('--epic-only', '--no-ship').returncode, 0)
        self.assertNotEqual(self.run_script('--epic-only', '--force', '--no-ship').returncode, 0)
        self.assertEqual(self.state()['_verify']['status'], 'needs-human')
        self.assertGreaterEqual(len(list(self.verify_dir().glob('gate-*.log'))), 2)
        self.assertFalse((self.root / 'fixed.txt').exists())

    def test_new_ignored_runtime_artifacts_are_tolerated(self):
        self.serve()
        result = self.run_script('--no-ship', mode='verifier-ignored-file')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.state()['_verify']['status'], 'pass')

    def test_new_unignored_runtime_files_are_preserved_and_refused(self):
        self.serve()
        result = self.run_script('--no-ship', mode='verifier-new-file')
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.state()['_verify']['status'], 'needs-human')
        self.assertEqual(self.state()['_verify']['unexpectedUntracked'], ['new-runtime-output.txt'])
        artifact = self.root / '.scratch/worktrees/verify-207/new-runtime-output.txt'
        self.assertEqual(artifact.read_text(), 'created during checks')
        self.assertNotEqual(self.run_script('--epic-only', '--force', '--no-ship').returncode, 0)
        self.assertTrue(artifact.exists())
        self.assertNotIn('_ship', self.state())

    def test_verifier_contradictory_and_missing_results_are_rejected(self):
        self.serve()
        for mode in ('verifier-contradictory', 'verifier-missing'):
            with self.subTest(mode=mode):
                result = self.run_script('--no-ship', mode=mode)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(self.state()['_verify']['status'], 'needs-human')
                self.assertNotIn('_ship', self.state())

    def test_new_verify_worktree_provisions_links(self):
        with (self.root / '.gitignore').open('a') as out: out.write('.env\n')
        (self.root / '.env').write_text('PRIVATE=value')
        self.git('add', '.gitignore'); self.git('commit', '-qm', 'Ignore local env')
        self.configure(verify=["test -L .env"])
        result = self.run_script('--no-ship')
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_changed_runtime_inputs_invalidate_verify_and_ship_but_not_the_review(self):
        self.serve()
        self.assertEqual(self.run_script().returncode, 0)
        before = len(self.calls())
        with (self.root / '.env.verify').open('a') as out: out.write('NEW_SECRET=secret-regression-value\n')
        self.assertEqual(self.run_script('--epic-only').returncode, 0)
        self.assertEqual(self.kinds()[before:], ['verifier', 'launch plan'])
        self.assertNotIn('secret-regression-value', json.dumps(self.state()))

    def test_closed_cached_pull_request_requires_attention(self):
        self.assertEqual(self.run_script().returncode, 0)
        prs = self.prs(); prs[0]['state'] = 'CLOSED'
        (self.root / 'prs.json').write_text(json.dumps(prs))
        result = self.run_script('--epic-only', '--force')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('closed', self.state()['_ship']['reason'].lower())
        self.assertNotEqual(self.run_script('--epic-only', '--force').returncode, 0)
        self.assertEqual(len(self.prs()), 1)

    def test_gate_runs_for_every_ticket_without_a_rebase(self):
        self.configure(gate=["echo checked >> gate.log"])
        result = self.run_script('--no-epic-review')
        self.assertEqual(result.returncode, 0, result.stderr)
        logs = list((self.root / '.scratch/run-tickets-commandcode/207').glob('*/gate-*.log'))
        self.assertEqual(len(logs), 2)

    def verify_dir(self):
        return self.root / ".scratch/run-tickets-commandcode/207/verify"

    def serve(self, **config):
        port = free_port()
        (self.root / "serve.py").write_text(SERVE)
        (self.root / ".env.verify").write_text(f"# local only\nPORT={port}\nexport VERIFY_TOKEN=\"s3cret-token\"\n")
        with (self.root / ".gitignore").open("a") as f:
            f.write(".env.verify\n")
        self.git("add", "serve.py", ".gitignore")
        self.configure(serve="python3 serve.py", ready=READY, serveEnv=".env.verify", readyTimeout=20,
                       gate=["true"], **config)
        self.env["TEST_PORT"] = str(port)
        return port

    def test_verify_commands_pass_after_the_epic_review(self):
        self.configure(verify=["echo first", "echo second"])
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stderr)
        state = self.state()
        self.assertEqual(state['_verify']['status'], 'pass')
        self.assertEqual(state['_verify']['head'], self.git('rev-parse', 'HEAD'))
        self.assertIn('first', (self.verify_dir() / 'cmd-1.log').read_text())
        self.assertIn('second', (self.verify_dir() / 'cmd-2.log').read_text())
        report = (self.verify_dir() / 'report.md').read_text()
        self.assertIn('PASS `echo first`', report)
        self.assertIn('skipped: no `serve`', report)
        self.assertNotIn(str(self.verify_dir() / 'report.md'), self.prompt(self.call('epic review')))
        self.assertEqual(self.kinds(), ['implement', 'implement', 'epic review', 'epic review', 'cross', 'launch plan'])
        self.assertFalse((self.root / '.scratch/worktrees/verify-207').exists())
        self.assertEqual(self.git('branch', '--list', 'cc/207/verify'), '')

    def test_verify_failure_gets_one_repair_then_re_verifies_and_fast_forwards(self):
        self.configure(verify=["test -f fixed.txt"], gate=["true"])
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.kinds(), ['implement', 'implement', 'epic review', 'epic review', 'cross', 'repair',
                                        'repair review', 'repair review', 'launch plan'])
        repair = self.call('repair')
        self.assertIn(str(self.skills / 'debugging-and-error-recovery' / 'SKILL.md'), self.prompt(repair))
        self.assertIn('$ test -f fixed.txt', self.prompt(repair))
        self.assertEqual(self.model(repair), 'deepseek/deepseek-v4.1-flash')
        self.assertTrue((self.root / 'fixed.txt').exists())  # The epic branch fast-forwarded to the fix.
        state = self.state()
        self.assertEqual(state['_verify']['head'], self.git('rev-parse', 'HEAD'))
        self.assertEqual(state['_verify']['status'], 'pass')
        self.assertTrue(state['_verify']['repaired'])
        self.assertTrue((self.verify_dir() / 'gate-1.log').exists())
        self.assertIn('one repair round ran', (self.verify_dir() / 'report.md').read_text())
        # glm, the last epic reviewer, reads only the repair; the SHIP then covers the repaired head.
        review = self.call('repair review')
        self.assertEqual(self.model(review), 'z-ai/glm-5.3-flash')
        tip = state['_review']['head']
        self.assertIn(f'git diff\n{tip}..HEAD', self.prompt(review))
        self.assertEqual(state['_verify']['repairReview']['status'], 'pass')
        self.assertEqual((state['_verify']['repairReview']['base'], state['_verify']['repairReview']['head']),
                         (tip, self.git('rev-parse', 'HEAD')))
        self.assertEqual(state['_ship']['head'], self.git('rev-parse', 'HEAD'))

    def test_verify_still_failing_needs_a_human_and_holds_the_ship(self):
        self.configure(verify=["test -f fixed.txt"], gate=["true"])
        result = self.run_script(mode='repair-noop')
        self.assertEqual(result.returncode, 1)
        state = self.state()
        self.assertEqual(state['_verify']['status'], 'needs-human')
        self.assertIn('still fails after one repair', state['_verify']['reason'])
        self.assertEqual(state['_review']['status'], 'ship')
        self.assertNotIn('_ship', state)
        self.assertEqual(self.kinds(), ['implement', 'implement', 'epic review', 'epic review', 'cross', 'repair'])
        wt = self.root / '.scratch/worktrees/verify-207'
        self.assertTrue((wt / 'other.txt').exists())
        self.assertFalse((self.root / 'other.txt').exists())
        self.assertEqual(self.labels(207), ['needs-human'])
        # A person fixes it in the kept worktree; the next run re-verifies without another repair.
        (wt / 'fixed.txt').write_text('by hand')
        subprocess.run(['git', 'add', 'fixed.txt'], cwd=wt, check=True)
        subprocess.run(['git', 'commit', '-qm', 'Fix by hand'], cwd=wt, check=True)
        self.unlabel(207)
        result = self.run_script('--epic-only')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.kinds(), ['implement', 'implement', 'epic review', 'epic review', 'cross', 'repair',
                                        'repair review', 'repair review', 'launch plan'])
        self.assertEqual((self.root / 'fixed.txt').read_text(), 'by hand')

    def test_verify_repair_touching_a_protected_file_is_not_merged(self):
        self.configure(verify=["test -f fixed.txt"], gate=["true"])
        result = self.run_script(mode='repair-protected')
        self.assertEqual(result.returncode, 1)
        self.assertIn('protected files (AGENTS.md)', self.state()['_verify']['reason'])
        self.assertFalse((self.root / 'fixed.txt').exists())

    def test_runtime_checks_serve_the_app_with_serve_env_and_stop_it(self):
        port = self.serve()
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.kinds(), ['implement', 'implement', 'epic review', 'epic review', 'cross', 'verifier',
                                        'launch plan'])
        verifier = self.call('verifier')
        self.assertEqual(self.model(verifier), 'minimax/minimax-m3.1-flash')
        self.assertEqual(verifier[verifier.index('--effort')+1], 'high')
        self.assertNotIn('--tools-enable', verifier)
        self.assertIn('checks.md', self.prompt(verifier))
        checks = (self.verify_dir() / 'checks.md').read_text()
        self.assertIn('## Parent issue #207', checks)
        self.assertIn('Checkpoint: after #210', checks)
        self.assertIn('answered hello from the app', (self.verify_dir() / 'check/final.txt').read_text())
        report = (self.verify_dir() / 'report.md').read_text()
        self.assertIn('VERIFY=PASS (1 VERIFIED, 0 FAILED, 0 UNVERIFIABLE)', report)
        self.assertNotIn('s3cret-token', result.stdout + result.stderr)
        with socket.socket() as sock:  # The app was stopped.
            self.assertNotEqual(sock.connect_ex(('127.0.0.1', port)), 0)

    def test_failed_runtime_check_is_repaired_then_the_whole_stage_reruns(self):
        self.serve(verify=["echo built"])
        result = self.run_script(mode='verify-fail')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.kinds(), ['implement', 'implement', 'epic review', 'epic review', 'cross', 'verifier',
                                        'repair', 'verifier', 'repair review', 'repair review', 'launch plan'])
        self.assertIn('FAILED runtime checks', self.prompt(self.call('repair')))
        self.assertTrue((self.root / 'fixed.txt').exists())

    def test_an_app_that_never_gets_ready_is_repaired_once_then_needs_a_human(self):
        (self.root / ".env.verify").write_text("PORT=1\n")
        with (self.root / ".gitignore").open("a") as f:
            f.write(".env.verify\n")
        self.git("add", ".gitignore")
        self.configure(serve="sleep 300 & echo $! > app.pid; wait", ready="false", readyTimeout=1,
                       serveEnv=".env.verify", gate=["true"])
        result = self.run_script()
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.kinds(), ['implement', 'implement', 'epic review', 'epic review', 'cross', 'repair'])
        self.assertIn('The app did not start for the runtime checks', self.prompt(self.call('repair')))
        self.assertEqual(self.state()['_verify']['status'], 'needs-human')
        self.assertIn('still fails after one repair', self.state()['_verify']['reason'])
        pid = int((self.root / '.scratch/worktrees/verify-207/app.pid').read_text())
        with self.assertRaises(ProcessLookupError):  # The whole process group was stopped.
            os.kill(pid, 0)

    def test_runtime_checks_refuse_without_a_separate_serve_env(self):
        (self.root / ".env").write_text("SECRET=1\n")
        for config, expected in [({}, "sets serve but no serveEnv"),
                                 ({"serveEnv": ".env.missing"}, "serveEnv .env.missing does not exist"),
                                 ({"serveEnv": ".env"}, "must not be the developer's .env")]:
            with self.subTest(config=config):
                self.configure(commit=False, serve="python3 serve.py", ready="true", **config)
                result = self.run_script('--dry-run')
                self.assertEqual(result.returncode, 1)
                self.assertIn(expected, result.stderr)
        self.configure(commit=False, serve="python3 serve.py", ready="true")
        self.assertEqual(self.run_script('--dry-run', '--no-verify').returncode, 0)

    def test_browser_refuses_until_the_devtools_server_is_registered(self):
        self.serve(browser=True)
        result = self.run_script('--dry-run')
        self.assertEqual(result.returncode, 1)
        self.assertIn('command-code mcp add --scope user --transport stdio chrome-devtools -- '
                      'npx -y chrome-devtools-mcp@latest --isolated', result.stderr)
        self.assertIn('"browser": false', result.stderr)
        self.assertFalse((self.root / 'agents.log').exists())
        self.env["MCP_LIST"] = "chrome-devtools: npx -y chrome-devtools-mcp@latest --isolated - Connected"
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stderr)
        verifier = self.call('verifier')
        self.assertIn('mcp__chrome-devtools__navigate_page', verifier[verifier.index('--tools-enable')+1])
        self.assertIn(str(self.skills / 'browser-testing-with-devtools' / 'SKILL.md'), self.prompt(verifier))
        self.assertNotIn('--tools-enable', self.calls()[0])

    def test_verifier_must_stay_read_only(self):
        self.serve()
        result = self.run_script(mode='verifier-edit')
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.state()['_verify']['status'], 'needs-human')
        self.assertIn('must be read-only', self.state()['_verify']['reason'])
        self.assertNotIn('repair', self.kinds())

    def test_interrupted_verifier_resumes_its_session(self):
        self.serve()
        self.assertEqual(self.run_script(mode='verifier-cap').returncode, 1)
        self.assertEqual(self.state()['_verify']['status'], 'turn-cap')
        result = self.run_script('--resume', '--epic-only', mode='verifier-cap')
        self.assertEqual(result.returncode, 0, result.stderr)
        resumed = self.call('verifier')
        self.assertEqual(resumed[resumed.index('--resume')+1], 'verify-session')

    def test_interrupted_verify_repair_resumes_its_session(self):
        self.configure(verify=["test -f fixed.txt"], gate=["true"])
        self.assertEqual(self.run_script(mode='repair-cap').returncode, 1)
        self.assertEqual(self.state()['_verify']['status'], 'turn-cap')
        result = self.run_script('--resume', '--epic-only', mode='repair-cap')
        self.assertEqual(result.returncode, 0, result.stderr)
        resumed = self.call('repair')
        self.assertIn('verify stage failed', self.prompt(resumed))
        self.assertEqual(resumed[resumed.index('--resume')+1], 'repair-session')
        self.assertTrue((self.root / 'fixed.txt').exists())


    # ── ship stage ───────────────────────────────────────────────────────

    def remote_head(self, branch='test'):
        out = subprocess.run(['git', 'ls-remote', '--heads', str(self.origin), branch], capture_output=True, text=True)
        return out.stdout.split()[0] if out.stdout.strip() else None

    def test_ship_pushes_and_opens_a_ready_pull_request_with_a_runner_written_body(self):
        self.plan_osmani()
        self.configure(verify=["echo first"])
        result = self.run_osmani()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.remote_head(), self.git('rev-parse', 'HEAD'))
        create = next(c for c in self.gh_calls() if c[:2] == ['pr', 'create'])
        self.assertNotIn('--draft', create)
        [pr] = self.prs()
        self.assertEqual((pr['base'], pr['head'], pr['title']), ('main', 'test', 'Epic title (#207)'))
        for text in ('## Tickets', '- #209 First slice', '## Verify', '- PASS `echo first`', '## Launch plan',
                     '## Rollback plan', '## Deferred findings', 'old bug in b.ts:2'):
            self.assertIn(text, pr['body'])
        plan = self.prompt(self.call('launch plan'))
        self.assertIn(str(self.skills / 'shipping-and-launch' / 'SKILL.md'), plan)
        self.assertIn('definition-of-done.md', plan)
        self.assertIn(str(self.verify_dir() / 'report.md'), plan)
        self.assertIn('no deploy section', plan)
        state = self.state()['_ship']
        self.assertEqual((state['status'], state['pr'], state['head']), ('pr-open', 300, self.git('rev-parse', 'HEAD')))

    def test_ship_edits_the_open_pull_request_for_a_new_head(self):
        self.configure(verify=["true"], prBase="develop")
        self.assertEqual(self.run_script().returncode, 0)
        self.issues.append({"number": 211, "title": "Third slice", "body": "Parent #207", "state": "OPEN"})
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len([c for c in self.gh_calls() if c[:2] == ['pr', 'create']]), 1)
        self.assertEqual(len([c for c in self.gh_calls() if c[:2] == ['pr', 'edit']]), 1)
        [pr] = self.prs()
        self.assertEqual(pr['base'], 'develop')
        self.assertIn('#211 Third slice', pr['body'])
        self.assertEqual(self.remote_head(), self.git('rev-parse', 'HEAD'))

    def test_ship_refuses_to_push_over_foreign_commits(self):
        self.assertEqual(self.run_script('--no-ship').returncode, 0)
        self.git("push", "-q", "origin", "test")
        other = self.origin.parent / "other"
        subprocess.run(['git', 'clone', '-q', '-b', 'test', str(self.origin), str(other)], check=True)
        (other / 'foreign.txt').write_text('someone else')
        for args in (['add', 'foreign.txt'], ['-c', 'user.email=x@y', '-c', 'user.name=X', 'commit', '-qm', 'Foreign'],
                     ['push', '-q', 'origin', 'test']):
            subprocess.run(['git', *args], cwd=other, check=True)
        foreign = self.remote_head()
        result = self.run_script('--epic-only')
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.state()['_ship']['status'], 'needs-human')
        self.assertIn('never force-pushes', self.state()['_ship']['reason'])
        self.assertEqual(self.remote_head(), foreign)
        self.assertFalse((self.root / 'prs.json').exists())
        self.assertEqual(self.run_script('--epic-only', '--force').returncode, 1)
        self.assertEqual(self.kinds().count('launch plan'), 1)  # The plan for this head is kept.

    def test_merge_refusals(self):
        result = self.run_script('--merge', '--no-verify')
        self.assertEqual(result.returncode, 2)
        self.assertIn('--merge needs the verify stage', result.stderr)
        result = self.run_script('--merge')  # Default config: verify has nothing to run.
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.state()['_ship']['status'], 'merge-refused')
        self.assertIn('verify stage ran nothing', self.state()['_ship']['reason'])
        self.assertFalse([c for c in self.gh_calls() if c[:2] in (['pr', 'checks'], ['pr', 'merge'])])

    def test_merge_waits_for_green_ci_then_merges_without_deleting_branches(self):
        self.configure(verify=["true"], mergeMethod="squash")
        result = self.run_script('--merge')
        self.assertEqual(result.returncode, 0, result.stderr)
        head = self.git('rev-parse', 'HEAD')
        self.assertIn(['pr', 'checks', '300', '--watch'], self.gh_calls())
        merge = next(c for c in self.gh_calls() if c[:2] == ['pr', 'merge'])
        self.assertEqual(merge, ['pr', 'merge', '300', '--squash', '--match-head-commit', head])
        self.assertEqual(self.state()['_ship']['status'], 'merged')
        self.assertEqual(self.prs()[0]['state'], 'MERGED')
        self.assertEqual(self.git('branch', '--list', 'test'), '* test')

    def test_red_ci_needs_a_human_and_never_merges(self):
        self.configure(verify=["true"])
        self.env["CHECKS_RC"] = "1"
        result = self.run_script('--merge')
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.state()['_ship']['status'], 'needs-human')
        self.assertIn('CI is red', self.state()['_ship']['reason'])
        self.assertFalse([c for c in self.gh_calls() if c[:2] == ['pr', 'merge']])
        self.assertEqual(self.kinds(), ['implement', 'implement', 'epic review', 'epic review', 'cross', 'launch plan'])

    def test_no_ship_stops_before_the_ship_stage(self):
        result = self.run_script('--no-ship')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.kinds(), ['implement', 'implement', 'epic review', 'epic review', 'cross'])
        self.assertIsNone(self.remote_head())

    def test_no_verify_is_named_in_the_launch_plan_and_the_pull_request(self):
        self.configure(verify=["false"])
        result = self.run_script('--no-verify')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('_verify', self.state())
        self.assertIn('verify skipped', self.prompt(self.call('launch plan')))
        self.assertIn('Verify skipped (--no-verify).', self.prs()[0]['body'])

    def test_interrupted_launch_plan_resumes_its_session(self):
        self.assertEqual(self.run_script(mode='plan-cap').returncode, 1)
        self.assertEqual(self.state()['_ship']['status'], 'turn-cap')
        result = self.run_script('--resume', '--epic-only', mode='plan-cap')
        self.assertEqual(result.returncode, 0, result.stderr)
        resumed = self.call('launch plan')
        self.assertEqual(resumed[resumed.index('--resume')+1], 'plan-session')
        self.assertEqual(self.state()['_ship']['status'], 'pr-open')


    # ── epic review ──────────────────────────────────────────────────────

    def created_issues(self):
        path = self.root / "issues.json"
        return json.loads(path.read_text())['created'] if path.exists() else []

    def test_colliding_reviewer_names_keep_both_reports(self):
        result = self.run_script('--epic-review-model', 'vendor-a/model,vendor-b/model', mode='collision')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(self.created_issues()), 1)
        self.assertEqual(self.state()['_review']['findings']['A1']['outcome'], 'confirmed')
        self.assertEqual(len(self.state()['_review']['findings']['A1']['fixes']), 2)

    def test_requirements_invalidate_completed_and_interrupted_reviews(self):
        self.assertEqual(self.run_script('--no-ship').returncode, 0)
        self.env['PARENT_BODY'] += '\n- [ ] New parent requirement'
        self.assertEqual(self.run_script('--epic-only', '--no-ship').returncode, 0)
        self.assertEqual(self.kinds().count('epic review'), 4)
        self.issues[0]['body'] += '\nNew ticket requirement'
        self.assertEqual(self.run_script('--epic-only', '--no-ship', mode='epic-cap').returncode, 1)
        self.env['PARENT_BODY'] += '\nChanged again'
        self.assertEqual(self.run_script('--resume', '--epic-only', '--no-ship').returncode, 0)
        self.assertEqual(self.kinds().count('epic review'), 8)
        self.assertNotIn('--resume', self.call('epic review'))

    def test_epic_only_resumes_failed_review_fix_ticket(self):
        self.env['GATE_CMDS'] = 'test "$(basename "$PWD")" != 400'
        self.assertEqual(self.run_script(mode='fix').returncode, 1)
        self.assertEqual(self.state()['_review']['phase'], 'fix')
        self.env['GATE_CMDS'] = 'true'
        self.unlabel(400)
        result = self.run_script('--resume', '--epic-only', mode='fix')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.state()['400']['status'], 'done')
        self.assertEqual(len(self.created_issues()), 1)

    def test_lost_create_result_is_found_in_the_same_run(self):
        self.env['CREATE_RESULT_LOST'] = '1'
        result = self.run_script(mode='fix')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(len(self.created_issues()), 1)
        self.assertEqual(self.state()['_review']['filed'], {'01': 400})

    def test_epic_only_recovers_issue_created_before_filing_result_was_saved(self):
        self.env['CREATE_RESULT_LOST'] = 'crash'
        self.assertNotEqual(self.run_script(mode='fix').returncode, 0)
        self.assertEqual(self.state()['_review']['phase'], 'file')
        self.assertEqual(self.state()['_review'].get('filed', {}), {})
        self.assertEqual(len(self.created_issues()), 1)
        self.env.pop('CREATE_RESULT_LOST')
        self.issues.append({'number': 211, 'title': 'Unfinished ordinary ticket',
                            'body': 'Parent #207', 'state': 'OPEN'})
        before = len(self.calls())
        refused = self.run_script('--resume', '--epic-only', mode='fix')
        self.assertEqual(refused.returncode, 1)
        self.assertIn('Epic incomplete', refused.stdout)
        self.assertEqual(len(self.calls()), before)
        self.issues.pop()
        result = self.run_script('--resume', '--epic-only', mode='fix')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(len(self.created_issues()), 1)
        self.assertEqual(self.kinds().count('epic review'), 2)

    def test_runtime_input_change_preserves_accepted_repair_coverage(self):
        self.configure(verify=['test -f fixed.txt'])
        self.assertEqual(self.run_script('--no-ship').returncode, 0)
        self.env['GATE_CMDS'] = 'echo changed gate'
        result = self.run_script('--epic-only', '--merge')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.state()['_ship']['status'], 'merged')
        self.assertEqual(self.kinds().count('epic review'), 2)
        self.assertEqual(self.kinds().count('repair review'), 2)  # one per epic reviewer

    def test_consecutive_repairs_extend_coverage_without_repeating_epic_review(self):
        self.configure(verify=['test -f "$REQUIRED_FIX"'])
        self.env['REQUIRED_FIX'] = 'fixed.txt'
        self.assertEqual(self.run_script('--no-ship').returncode, 0)
        first = self.git('rev-parse', 'HEAD')
        self.env['REQUIRED_FIX'] = 'fixed-again.txt'
        self.env['GATE_CMDS'] = 'echo second verification'
        result = self.run_script('--epic-only', '--no-ship')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        second = self.git('rev-parse', 'HEAD')
        self.assertNotEqual(first, second)
        self.assertEqual(self.state()['_review']['acceptedRepairs'], [first, second])
        self.env['GATE_CMDS'] = 'echo third verification'
        result = self.run_script('--epic-only', '--merge')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.kinds().count('epic review'), 2)
        self.assertEqual(self.kinds().count('repair review'), 4)  # two repairs, two reviewers each

    def test_partial_malformed_findings_are_rejected(self):
        result = self.run_script(mode='mixed-findings')
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.state()['_review']['status'], 'needs-human')
        self.assertNotIn('launch plan', self.kinds())

    def test_cross_examination_requires_evidence(self):
        result = self.run_script(mode='cross-empty')
        self.assertEqual(result.returncode, 1)
        self.assertIn('evidence', self.state()['_review']['reason'])

    def test_follow_up_requires_evidence(self):
        result = self.run_script(mode='fix-empty')
        self.assertEqual(result.returncode, 1)
        self.assertIn('evidence', self.state()['_review']['reason'])

    def test_confirmed_blocking_findings_become_fix_tickets_then_one_follow_up_ships(self):
        result = self.run_script(mode='fix')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.kinds(), ['implement', 'implement', 'epic review', 'epic review', 'cross', 'cross',
                                        'ticket writer', 'implement', 'follow-up', 'follow-up', 'launch plan'])
        writer = self.call('ticket writer')  # deepseek, the first reviewer, in its own session
        self.assertEqual((self.model(writer), writer[writer.index('--resume')+1]),
                         ('deepseek/deepseek-v4.1-flash', 'epic-D'))
        self.assertIn(str(self.skills / 'to-tickets' / 'SKILL.md'), self.prompt(writer))
        self.assertIn('skip every\nstep that asks the user', self.prompt(writer))
        [issue] = self.created_issues()
        self.assertEqual((issue['number'], issue['title']), (400, 'Fix the total'))
        for text in ('## Parent\n#207', '## Acceptance criteria', '## Findings\nD2, G1', 'draft 01 -->'):
            self.assertIn(text, issue['body'])
        self.assertIn(['issue', 'edit', '400', '--add-label', 'epic-review-fix'], self.gh_calls())
        self.assertIn('#400', self.prompt(self.call('implement')))  # The fix ticket ran like any ticket.
        follow = self.call('follow-up')
        self.assertIn('IDs: D2, G1', self.prompt(follow))
        state = self.state()
        self.assertEqual(state['400']['status'], 'done')
        review = state['_review']
        self.assertEqual((review['status'], review['fixTickets'], review['head']),
                         ('ship', [400], self.git('rev-parse', 'HEAD')))
        self.assertNotEqual(review['start'], review['head'])
        closes = sorted(int(c[2]) for c in self.gh_calls() if c[:2] == ['issue', 'close'])
        self.assertEqual(closes, [209, 210, 400])
        report = (self.root / '.scratch/run-tickets-commandcode/207/review/report.md').read_text()
        self.assertIn('- D2 (deepseek) a.ts:1', report)
        self.assertIn('glm: FIXED a.ts:1 counts once', report)
        self.assertIn('- #400 Fix the total', self.prs()[0]['body'])
        # Same head: nothing reruns, nothing is filed or closed again.
        self.assertEqual(self.run_script('--epic-only', mode='fix').returncode, 0)
        self.assertEqual(len(self.created_issues()), 1)
        self.assertEqual(self.kinds().count('epic review'), 2)

    def test_a_fix_ticket_still_not_fixed_after_the_follow_up_needs_a_human(self):
        result = self.run_script(mode='fix-not-fixed')
        self.assertEqual(result.returncode, 1)
        review = self.state()['_review']
        self.assertEqual(review['status'], 'needs-human')
        self.assertIn('still not fixed after the fix tickets: D2, G1', review['reason'])
        self.assertFalse([c for c in self.gh_calls() if c[:2] == ['issue', 'close']])
        self.assertNotIn('launch plan', self.kinds())
        before = len(self.calls())
        self.assertEqual(self.run_script('--epic-only', '--force', mode='fix-not-fixed').returncode, 1)
        self.assertEqual(len(self.calls()), before)  # Same head: still blocked, no agent asked again.

    def human_fix(self, name):
        (self.checkout() / name).write_text("fixed by a person\n")
        self.git("add", name)
        self.git("commit", "-qm", f"Fix {name}")
        return self.git("rev-parse", "HEAD")

    def test_a_persons_fixes_after_a_blocked_review_get_the_repair_review_not_a_fresh_one(self):
        self.assertEqual(self.run_script(mode='fix-not-fixed').returncode, 1)
        fix_head = self.state()['_review']['fixHead']
        first = self.human_fix('human-1.txt')
        self.env['REPAIR'] = 'regression'
        self.assertEqual(self.run_script('--epic-only', '--force', mode='fix-not-fixed').returncode, 1)
        review = self.state()['_review']
        self.assertEqual((review['phase'], review['repairHead']), ('blocked', first))
        self.assertIn('still blocks on G2', review['reason'])
        repair = self.call('epic repair')
        self.assertIn(f'git diff {fix_head}..HEAD', self.prompt(repair))
        self.assertIn('IDs: D2, G1', self.prompt(repair))
        self.assertEqual(repair[repair.index('--resume')+1], 'epic-G')  # The last reviewer's own session.
        before = len(self.calls())
        self.assertEqual(self.run_script('--epic-only', '--force', mode='fix-not-fixed').returncode, 1)
        self.assertEqual(len(self.calls()), before)  # Same head: still blocked, no agent asked again.

        second = self.human_fix('human-2.txt')
        self.env['REPAIR'] = 'fixed'
        result = self.run_script('--epic-only', '--force', mode='fix-not-fixed')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('IDs: G2', self.prompt(self.call('epic repair')))
        self.assertEqual(self.kinds().count('epic review'), 2)  # Never a fresh review of the whole epic.
        self.assertEqual(self.kinds().count('epic repair'), 2)
        review = self.state()['_review']
        self.assertEqual((review['status'], review['head']), ('ship', second))
        self.assertIn(second, review['acceptedRepairs'])
        report = (self.root / '.scratch/run-tickets-commandcode/207/review/report.md').read_text()
        self.assertIn(f'repair review at {second[:8]}: FIXED a.ts:1 counts once', report)
        self.assertIn('- G2 (glm) d.ts:1 — the repair crashes', report)

    def test_a_repair_review_that_still_finds_it_not_fixed_needs_a_human(self):
        self.assertEqual(self.run_script(mode='fix-not-fixed').returncode, 1)
        self.human_fix('human-1.txt')
        self.env['REPAIR'] = 'not-fixed'
        self.assertEqual(self.run_script('--epic-only', '--force', mode='fix-not-fixed').returncode, 1)
        review = self.state()['_review']
        self.assertEqual(review['status'], 'needs-human')
        self.assertIn('still blocks on D2, G1', review['reason'])
        self.assertNotIn('launch plan', self.kinds())

    def test_a_regression_the_fixes_introduce_needs_a_human(self):
        result = self.run_script(mode='fix-regression')
        self.assertEqual(result.returncode, 1)
        self.assertIn('the fixes introduced: D3', self.state()['_review']['reason'])
        self.assertIn('Cross-examination of the follow-up review', self.prompt(self.call('cross')))

    def test_a_disputed_finding_never_blocks_and_reaches_the_pull_request(self):
        result = self.run_script(mode='dispute')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('ticket writer', self.kinds())
        self.assertEqual(self.state()['_review']['findings']['D2']['outcome'], 'disputed')
        body = self.prs()[0]['body']
        self.assertIn('## Disputed findings', body)
        self.assertIn('the total counts twice — a.ts:1 adds it again — disputed by glm', body)
        posted = (self.root / '.scratch/run-tickets-commandcode/207/review/findings.md').read_text()
        self.assertIn('## Disputed findings', posted)

    def test_a_single_reviewer_checks_itself_and_withdrawn_findings_never_block(self):
        result = self.run_script('--epic-review-model', 'glm', mode='self-withdraw')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.kinds(), ['implement', 'implement', 'epic review', 'cross', 'launch plan'])
        check = self.call('cross')
        self.assertIn('Self-check for epic #207', self.prompt(check))
        self.assertEqual(check[check.index('--resume')+1], 'epic-G')
        self.assertEqual(self.state()['_review']['findings']['G1']['outcome'], 'withdrawn')

    def test_a_withdrawal_of_another_reviewers_finding_is_ignored(self):
        result = self.run_script(mode='stray-withdraw')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("ignoring glm's withdrawal of D1", result.stderr)
        d1 = self.state()['_review']['findings']['D1']
        self.assertEqual((d1['outcome'], d1.get('withdrawn')), ('confirmed', None))

    def test_epic_reviewers_are_one_or_two_different_models(self):
        for models in ('flash,deepseek', 'flash,glm,minimax', ''):
            with self.subTest(models=models):
                result = self.run_script('--dry-run', '--epic-review-model', models)
                self.assertEqual(result.returncode, 2)
                self.assertIn('one or two different models', result.stderr)
        result = self.run_script('--dry-run', '--epic-review-model', 'claude')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('epic review  claude-sonnet-5-5, self-checked', result.stdout)
        self.assertIn('the epic review shares deepseek/deepseek-v4.1-flash with the implementer',
                      self.run_script('--dry-run').stderr)

    def test_unusable_epic_review_reports_need_a_human(self):
        for mode, expected in (('review-contradict', 'contradictory report'), ('cross-missing', 'must answer each of D1'),
                               ('writer-bad', 'must appear in exactly one draft')):
            with self.subTest(mode=mode):
                self.setUp()
                result = self.run_script(mode=mode)
                self.assertEqual(result.returncode, 1)
                self.assertEqual(self.state()['_review']['status'], 'needs-human')
                self.assertIn(expected, self.state()['_review']['reason'])
                self.assertFalse(self.created_issues())

    def test_epic_reviewer_without_its_end_line_is_asked_once_then_proceeds(self):
        result = self.run_script(mode='epic-missing-once')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.kinds()[-5:], ['epic review', 'epic review', 'end-line nudge', 'cross', 'launch plan'])
        nudge = self.call('end-line nudge')
        self.assertEqual(nudge[nudge.index('--resume')+1], 'epic-D')
        self.assertIn('VERDICT=SHIP when nothing is BLOCKING', self.prompt(nudge))
        self.assertEqual(self.state()['_review']['status'], 'ship')
        self.assertIn('D1 DEFERRED', (self.root / '.scratch/run-tickets-commandcode/207/review/d-deepseek/review/final.txt').read_text())

    def test_epic_reviewer_missing_its_end_line_twice_needs_a_human(self):
        result = self.run_script(mode='epic-missing')
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.state()['_review']['status'], 'needs-human')
        self.assertIn('does not end with VERDICT=', self.state()['_review']['reason'])
        self.assertEqual(self.kinds().count('end-line nudge'), 1)

    def test_cross_examination_without_its_end_line_is_asked_once(self):
        result = self.run_script(mode='cross-end-missing-once')
        self.assertEqual(result.returncode, 0, result.stderr)
        nudge = self.call('end-line nudge')
        cross = self.call('cross')
        self.assertEqual(nudge[nudge.index('--resume')+1], cross[cross.index('--resume')+1])
        self.assertIn('as it stands: CHECK=DONE.', self.prompt(nudge))
        self.assertEqual(self.state()['_review']['findings']['D1']['outcome'], 'confirmed')

    def test_interrupted_epic_reviewer_resumes_its_own_session(self):
        self.assertEqual(self.run_script(mode='epic-cap').returncode, 1)
        self.assertEqual(self.state()['_review']['status'], 'turn-cap')
        result = self.run_script('--resume', '--epic-only', mode='epic-cap')
        self.assertEqual(result.returncode, 0, result.stderr)
        rounds = [c for c, k in zip(self.calls(), self.kinds()) if k == 'epic review']
        self.assertEqual(len(rounds), 3)  # glm's finished review is kept; only deepseek resumes.
        self.assertEqual(rounds[-1][rounds[-1].index('--resume')+1], 'epic-D')

    def test_a_failed_repair_review_keeps_the_repair_out_of_the_epic(self):
        self.configure(verify=["test -f fixed.txt"], gate=["true"])
        result = self.run_script(mode='repair-review-fail')
        self.assertEqual(result.returncode, 1)
        self.assertIn('repair review by deepseek/deepseek-v4.1-flash found blocking problems', self.state()['_verify']['reason'])
        self.assertFalse((self.root / 'fixed.txt').exists())
        self.assertNotIn('_ship', self.state())

    def test_legacy_cached_repair_pass_requires_a_new_validated_report(self):
        self.configure(verify=['test -f fixed.txt'])
        self.assertEqual(self.run_script(mode='repair-review-fail').returncode, 1)
        state = self.state()
        state['_verify']['repairReview'].update(status='pass', protocol=2)
        path = self.root / '.scratch/run-tickets-commandcode/207/state.json'
        path.write_text(json.dumps(state))
        result = self.run_script('--epic-only', '--force', mode='repair-review-fail')
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(self.kinds().count('repair review'), 2)
        self.assertFalse((self.root / 'fixed.txt').exists())
        self.assertNotIn('acceptedRepairs', self.state()['_review'])

    def test_changed_requirements_invalidate_cached_repair_pass_at_same_heads(self):
        self.configure(verify=['test -f fixed.txt'])
        self.assertEqual(self.run_script(mode='repair-review-fail').returncode, 1)
        state = self.state()
        state['_verify']['repairReview'].update(status='pass', protocol=state['_review']['protocol'],
                                                fingerprint=state['_review']['fingerprint'])
        path = self.root / '.scratch/run-tickets-commandcode/207/state.json'
        path.write_text(json.dumps(state))
        self.env['PARENT_BODY'] += '\n- [ ] New requirement for the repair'
        result = self.run_script('--epic-only', '--force', mode='repair-review-fail')
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(self.kinds().count('epic review'), 4)
        self.assertEqual(self.kinds().count('repair review'), 2)
        self.assertFalse((self.root / 'fixed.txt').exists())

    def test_merge_needs_the_repair_review_to_carry_the_ship_verdict(self):
        self.configure(verify=["test -f fixed.txt"], gate=["true"])
        result = self.run_script('--merge')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.state()['_ship']['status'], 'merged')
        self.assertNotEqual(self.state()['_review']['head'], self.git('rev-parse', 'HEAD'))

    # ── stage bookkeeping ────────────────────────────────────────────────

    def test_stages_skip_while_valid_and_rerun_for_a_new_head(self):
        self.configure(verify=["echo verified"])
        self.assertEqual(self.run_script().returncode, 0)
        result = self.run_script('--epic-only')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(self.calls()), 6)
        self.assertIn('Verify stage already passed', result.stdout)
        self.assertIn('Epic review already said SHIP', result.stdout)
        self.assertIn('already up to date', result.stdout)
        first = self.state()
        self.issues.append({"number": 211, "title": "Third slice", "body": "Parent #207", "state": "OPEN"})
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.kinds(), ['implement', 'implement', 'epic review', 'epic review', 'cross', 'launch plan',
                                        'implement', 'epic review', 'epic review', 'cross', 'launch plan'])
        head = self.git('rev-parse', 'HEAD')
        state = self.state()
        self.assertNotEqual(first['_verify']['head'], head)
        self.assertEqual([state[k]['head'] for k in ('_verify', '_review', '_ship')], [head] * 3)

    def test_a_later_verify_does_not_repeat_the_epic_review(self):
        self.configure(verify=["true"])
        self.assertEqual(self.run_script('--no-verify', '--no-ship').returncode, 0)
        self.assertEqual(self.run_script('--epic-only', '--no-ship').returncode, 0)
        self.assertEqual(self.kinds(), ['implement', 'implement', 'epic review', 'epic review', 'cross'])
        self.assertEqual(self.state()['_verify']['status'], 'pass')

    def test_skip_flag_combinations(self):
        result = self.run_script('--epic-only', '--no-verify', '--no-epic-review')
        self.assertEqual(result.returncode, 2)
        self.assertIn('leaves nothing to run', result.stderr)
        self.configure(verify=["true"])
        self.assertEqual(self.run_script('--no-epic-review').returncode, 0)
        self.assertEqual(self.kinds(), ['implement', 'implement'])
        self.assertEqual(self.state()['_verify']['status'], 'pass')
        self.assertNotIn('_ship', self.state())

    def test_dry_run_lists_the_stages(self):
        self.configure(verify=["true", "true"], prBase="master")
        result = self.run_script('--dry-run', '--merge')
        self.assertEqual(result.returncode, 0, result.stderr)
        for line in ('tickets      2 to run', 'verify       2 command(s); runtime checks off (no serve)',
                     'epic review  deepseek/deepseek-v4.1-flash + z-ai/glm-5.3-flash, cross-examined',
                     'ship         launch plan (deepseek/deepseek-v4.1-flash), push, pull request into master; '
                     'then --merge (merge)'):
            self.assertIn(line, result.stdout)
        result = self.run_script('--dry-run', '--no-verify', '--no-ship')
        self.assertIn('verify       skipped (--no-verify)', result.stdout)
        self.assertIn('ship         skipped (--no-ship)', result.stdout)
        self.assertIn('epic review, verify, ship: skipped (--only)', self.run_script('--dry-run', '--only', '209').stdout)
        self.assertLess(result.stdout.index('epic review'), result.stdout.index('verify  '))

    def test_pocock_checks_the_skills_of_its_enabled_stages(self):
        shutil.rmtree(self.skills / "shipping-and-launch")
        result = self.run_script('--dry-run')
        self.assertEqual(result.returncode, 1)
        self.assertIn('shipping-and-launch/SKILL.md', result.stderr)
        self.assertEqual(self.run_script('--dry-run', '--no-ship').returncode, 0)
        shutil.rmtree(self.skills / "debugging-and-error-recovery")
        self.assertEqual(self.run_script('--dry-run', '--no-ship').returncode, 0)  # Verify has nothing to run.
        self.configure(verify=["true"])
        result = self.run_script('--dry-run', '--no-ship')
        self.assertEqual(result.returncode, 1)
        self.assertIn('debugging-and-error-recovery/SKILL.md', result.stderr)


if __name__ == '__main__':
    unittest.main()
