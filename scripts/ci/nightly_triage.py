#!/usr/bin/env python3
"""Nightly CI triage consumer: turn nightly reds into tracked TTenrec tasks.

Reads the latest scheduled ``ci.yml`` run (or an explicit ``--run-id``),
classifies every job and reports it as markdown:

* quarantined jobs (``.github/ci/quarantine.json``, schema
  ``voice-ci-quarantine-v1``) land in "quarantined, not validated" and never
  spawn a task;
* registered known residuals (see ``KNOWN_RESIDUALS``) are annotated with the
  task that already owns them and never spawn a task;
* every other non-success job is deduped against TTenrec: an open task gets a
  comment with the run link, otherwise a ``CI-NIGHTLY-<JOBSLUG>`` bug is created.

``--dry-run`` performs GitHub reads only: no TTenrec call of any kind is issued,
so no task is created, commented or searched.

Pure standard library. Every external command goes through ``Runner`` so the
unit tests stay offline.
"""

import argparse
import collections
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
QUARANTINE_PATH = ROOT / '.github/ci/quarantine.json'
QUARANTINE_SCHEMA = 'voice-ci-quarantine-v1'
WORKFLOW = 'ci.yml'

TT_URL_DEFAULT = 'http://192.168.0.109:30990'
TT_PROJECT_DEFAULT = 'voice'
TT_EPOCH = 'POLISH'
TT_ACTOR = 'Opencode-Nightly-Consumer'
TASK_CODE_PREFIX = 'CI-NIGHTLY-'
SEARCH_LIMIT = 10

CLASSIFICATIONS = ('success', 'skipped', 'failure', 'cancelled', 'timed_out')
CLOSED_STATUSES = frozenset({'done', 'archived'})

EXCERPT_LINES = 25
EXCERPT_LINE_CHARS = 240
EXCERPT_CHARS = 6000
TEXT_LIMIT = 9000

STRONG_RE = re.compile(
    r'##\[error\]|exit code|rejected|collector failure|\bFAIL\b|\bpanic\b|\bassert\b|Error:',
    re.IGNORECASE)
SIGNAL_RE = re.compile(
    r'##\[error\]|\berror\b|\bfail(?:ed|ure|s)?\b|rejected|exit code|timed out|panic|assert',
    re.IGNORECASE)
NOISE_RE = re.compile(
    r'\[new (?:branch|tag)\]|Post job cleanup|Cleaning up orphan processes|'
    r'##\[group\]|##\[endgroup\]')
TRANSIENT_RE = re.compile(
    r'tls|502|503|504|bad gateway|unavailable|timed? ?out|connection (?:reset|refused)|'
    r'eof|temporar|handshake',
    re.IGNORECASE)

# Registered, contract-bound residuals: a red that is already owned by a task and
# must be annotated instead of spawning a new one. Extend this table only with a
# job name plus a signature that is unambiguous in the failing job log.
KNOWN_RESIDUALS = (
    {
        'job': 'voice-history-audit',
        'signatures': (
            'F13 collector failure: category=unknown',
            'NATIVE-P3 source rejected: bridge_master_event',
        ),
        'reference': 'CI-HISTORY',
        'note': 'registered contract-bound F13 provenance residual '
                '(docs/todo/ci.md F13 bridge-residual entries; TT CI-HISTORY)',
    },
)


class CommandError(RuntimeError):
    """An external command failed or returned unusable output."""


class LogCapture:
    """Bounded view of a streamed job log."""

    def __init__(self, ok, error='', tail=(), signal=(), strong=(), hits=(), matched=(), lines=0):
        self.ok = ok
        self.error = error
        self.tail = list(tail)
        self.signal = list(signal)
        self.strong = list(strong)
        self.hits = list(hits)
        self.matched = set(matched)
        self.lines = lines

    def excerpt(self, hits=()):
        """Prefer registered-signature hits and strong diagnostics, then the tail."""
        chosen = [*hits, *self.strong] or self.signal or self.tail
        deduped = []
        for line in chosen:
            if line not in deduped:
                deduped.append(line)
        text = '\n'.join(line[:EXCERPT_LINE_CHARS] for line in deduped[-EXCERPT_LINES:])
        return text[:EXCERPT_CHARS]


class Runner:
    """Subprocess wrapper with bounded retries for unstable GitHub/TTenrec APIs."""

    def __init__(self, retries=3, delay=2.0, sleep=time.sleep):
        self.retries = retries
        self.delay = delay
        self.sleep = sleep
        self.calls = []

    @staticmethod
    def _transient(text):
        return bool(TRANSIENT_RE.search(text or ''))

    @staticmethod
    def _label(argv):
        return ' '.join(str(part) for part in argv[:3])

    def _retry(self, attempt):
        if attempt >= self.retries:
            return False
        self.sleep(self.delay)
        return True

    def text(self, argv, timeout=90):
        """Run a command and return stdout, retrying transient API failures."""
        label = self._label(argv)
        last = 'not attempted'
        for attempt in range(1, self.retries + 1):
            self.calls.append(list(argv))
            try:
                result = subprocess.run(argv, capture_output=True, text=True,
                                        encoding='utf-8', errors='replace',
                                        timeout=timeout)
            except (OSError, subprocess.TimeoutExpired) as error:
                last = 'execution failed: %s' % error
            else:
                if result.returncode == 0:
                    return result.stdout
                last = 'exit %d: %s' % (result.returncode,
                                        (result.stderr or result.stdout or '').strip()[:400])
                if not self._transient(last):
                    raise CommandError('%s failed (%s)' % (label, last))
            if not self._retry(attempt):
                break
        raise CommandError('%s failed after %d attempts (%s)' % (label, self.retries, last))

    def json(self, argv, timeout=90):
        stdout = self.text(argv, timeout=timeout)
        try:
            return json.loads(stdout)
        except ValueError as error:
            raise CommandError('unparsable JSON from %s: %s' % (self._label(argv), error)) from error

    def log(self, argv, signatures=(), timeout=300):
        """Stream a job log keeping a bounded tail, diagnostics and signature hits.

        ``signatures`` is an iterable of ``(key, needle)`` pairs; a needle found
        anywhere in the log marks its key as matched.
        """
        label = self._label(argv)
        last = 'not attempted'
        for attempt in range(1, self.retries + 1):
            self.calls.append(list(argv))
            try:
                capture = self._stream(argv, tuple(signatures), timeout)
            except (OSError, subprocess.TimeoutExpired) as error:
                last = 'execution failed: %s' % error
            else:
                if capture.ok:
                    return capture
                last = capture.error
                if not self._transient(last):
                    raise CommandError('%s failed (%s)' % (label, last))
            if not self._retry(attempt):
                break
        raise CommandError('%s failed after %d attempts (%s)' % (label, self.retries, last))

    def _stream(self, argv, signatures, timeout):
        with tempfile.TemporaryFile(mode='w+', encoding='utf-8', errors='replace') as errfile:
            process = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=errfile,
                                       text=True, encoding='utf-8', errors='replace')
            tail = collections.deque(maxlen=EXCERPT_LINES)
            signal = collections.deque(maxlen=EXCERPT_LINES)
            strong = collections.deque(maxlen=EXCERPT_LINES)
            hits = collections.deque(maxlen=EXCERPT_LINES)
            matched, lines = set(), 0
            try:
                for line in process.stdout:
                    line = line.rstrip('\n')
                    lines += 1
                    hit = False
                    for key, needle in signatures:
                        if needle in line:
                            matched.add(key)
                            hit = True
                    if hit:
                        hits.append(line)
                    if NOISE_RE.search(line):
                        continue
                    tail.append(line)
                    if SIGNAL_RE.search(line) and (not signal or signal[-1] != line):
                        signal.append(line)
                    if STRONG_RE.search(line) and (not strong or strong[-1] != line):
                        strong.append(line)
                process.stdout.close()
                code = process.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
                return LogCapture(False, 'log stream timed out')
            errfile.seek(0)
            stderr = errfile.read()
        if code != 0:
            return LogCapture(False, 'exit %d: %s' % (code, stderr.strip()[:400]))
        return LogCapture(True, tail=tail, signal=signal, strong=strong, hits=hits,
                          matched=matched, lines=lines)


def classify(job):
    """Map a GitHub job conclusion onto a reported classification."""
    conclusion = str(job.get('conclusion') or '').strip().lower()
    return conclusion if conclusion in CLASSIFICATIONS else 'other'


def job_slug(name):
    slug = re.sub(r'[^A-Za-z0-9]+', '-', str(name)).strip('-').upper()
    return slug[:64 - len(TASK_CODE_PREFIX)].strip('-') or 'JOB'


def task_code(job_name):
    return TASK_CODE_PREFIX + job_slug(job_name)


def load_quarantine(path):
    """Return ``({job: entry}, gaps)`` for the quarantine registry.

    An unreadable or foreign-schema registry yields an empty registry plus a
    data gap, so quarantined jobs stay visible as reds instead of disappearing.
    """
    gaps = []
    try:
        payload = json.loads(Path(path).read_text(encoding='utf-8'))
    except OSError as error:
        return {}, ['quarantine registry unreadable (%s); quarantined jobs are not excluded' % error]
    except ValueError as error:
        return {}, ['quarantine registry is not valid JSON (%s); quarantined jobs are not excluded'
                    % error]
    if not isinstance(payload, dict) or payload.get('schema') != QUARANTINE_SCHEMA:
        return {}, ['quarantine registry schema is not %s; quarantined jobs are not excluded'
                    % QUARANTINE_SCHEMA]
    entries = payload.get('entries')
    if not isinstance(entries, list):
        return {}, ['quarantine registry has no entries list; quarantined jobs are not excluded']
    registry = {}
    for entry in entries:
        if isinstance(entry, dict) and isinstance(entry.get('job'), str) and entry['job']:
            registry[entry['job']] = entry
        else:
            gaps.append('quarantine registry entry without a usable job name was ignored')
    return registry, gaps


def is_open(item):
    """A task is open unless it is done, archived or explicitly marked archived."""
    if not isinstance(item, dict) or item.get('archived'):
        return False
    status = str(item.get('status') or '').strip().lower()
    return status not in CLOSED_STATUSES


def dedupe(job_name, items, code):
    """Select the open task that already tracks this job red.

    Returns ``(target, how, related)``. Only an exact code match or a title that
    names the job is actioned; snippet-only mentions are reported for review.
    """
    open_items = [item for item in items if is_open(item)]
    needle = str(job_name).lower()
    for item in open_items:
        if item.get('code') == code:
            return item, 'code', open_items
    for item in open_items:
        if needle in str(item.get('title') or '').lower():
            return item, 'title', open_items
    if any(item.get('code') == code for item in items):
        return None, 'closed-code', open_items
    return None, None, open_items


def tt_argv(prefix, url, project, *args):
    return [*prefix, '--url', url, '--project', project, *args]


def failed_steps(job):
    return [str(step.get('name')) for step in job.get('steps') or []
            if isinstance(step, dict) and step.get('conclusion') == 'failure']


def red_text(run, job, excerpt, action):
    """Markdown body shared by created tasks and comments."""
    lines = [
        'Nightly CI red: job `%s` concluded `%s`.' % (job.get('name'), job.get('conclusion')),
        '',
        '- run: %s' % run.get('url'),
        '- job: %s' % job.get('url'),
        '- run id: %s (created %s, event %s)' % (run.get('databaseId'), run.get('createdAt'),
                                                run.get('event')),
        '- failed steps: %s' % (', '.join(failed_steps(job)) or 'not reported by the API'),
        '- action: %s' % action,
        '',
        'Failing excerpt:',
        '',
        '```',
        excerpt or '(no log excerpt available)',
        '```',
    ]
    return '\n'.join(lines)[:TEXT_LIMIT]


def resolve_run(runner, gh, run_id, gaps):
    """Return run metadata including its jobs."""
    if run_id:
        selected = str(run_id)
    else:
        listing = runner.json([*gh, 'run', 'list', '--workflow=' + WORKFLOW, '--event', 'schedule',
                               '--limit', '1', '--json', 'databaseId,createdAt,conclusion'])
        if not isinstance(listing, list) or not listing:
            raise CommandError('no scheduled %s run found' % WORKFLOW)
        selected = str(listing[0].get('databaseId'))
    payload = runner.json([*gh, 'run', 'view', selected, '--json',
                           'jobs,url,conclusion,createdAt,status,event,headBranch'])
    if not isinstance(payload, dict) or not isinstance(payload.get('jobs'), list):
        raise CommandError('run %s returned no job list' % selected)
    payload.setdefault('databaseId', selected)
    if str(payload.get('status') or '').lower() not in ('completed', ''):
        gaps.append('run %s status is %s; the job set may be incomplete'
                    % (selected, payload.get('status')))
    return payload


def job_log(runner, gh, job, signatures=()):
    return runner.log([*gh, 'run', 'view', '--job', str(job.get('databaseId')), '--log-failed'],
                      signatures=signatures)


def triage(options, runner):
    """Classify one nightly run and return ``(report, write_failed)``."""
    gaps = []
    gh = options.gh_cmd
    tt = options.tt_cmd
    quarantine, quarantine_gaps = load_quarantine(options.quarantine)
    gaps.extend(quarantine_gaps)

    try:
        run = resolve_run(runner, gh, options.run_id, gaps)
    except CommandError as error:
        return '\n'.join(['# Nightly CI triage', '', '## Data gaps', '',
                          '- run could not be read: %s' % error]), True

    jobs = run['jobs']
    counts = collections.Counter()
    reds, quarantined, residuals, unverified = [], [], [], []
    write_failed = False

    for job in jobs:
        name = str(job.get('name') or '(unnamed job)')
        kind = classify(job)
        counts[kind] += 1
        entry = quarantine.get(name)
        if entry is not None and kind != 'success':
            quarantined.append({'job': name, 'kind': kind, 'entry': entry})
            if kind != 'skipped':
                gaps.append('quarantined job `%s` concluded `%s` instead of skipped; registry task '
                            '%s owns it, confirm the quarantine is still valid'
                            % (name, job.get('conclusion'), entry.get('task') or 'unknown'))
            continue
        if kind in ('success', 'skipped'):
            continue

        residual = next((item for item in KNOWN_RESIDUALS if item['job'] == name), None)
        signatures = tuple((index, needle)
                           for index, needle in enumerate(residual['signatures'])) if residual else ()
        excerpt, matched, log_gap, log_ok = '', set(), None, False
        if job.get('databaseId'):
            try:
                capture = job_log(runner, gh, job, signatures)
                matched = capture.matched
                log_ok = True
                excerpt = capture.excerpt(capture.hits if residual is not None else ())
            except CommandError as error:
                log_gap = 'log for `%s` could not be read (%s)' % (name, error)
        else:
            log_gap = 'job `%s` has no databaseId; no log excerpt was fetched' % name
        if log_gap:
            gaps.append(log_gap)
        if kind == 'other':
            gaps.append('job `%s` has unclassified conclusion `%s`' % (name, job.get('conclusion')))
        if residual is not None and matched:
            residuals.append({'job': name, 'kind': kind, 'residual': residual,
                              'matched': residual['signatures'][min(matched)], 'excerpt': excerpt})
            continue
        if residual is not None and not log_ok:
            unverified.append({'job': name, 'kind': kind, 'residual': residual, 'excerpt': excerpt})
            gaps.append('job `%s` matches known residual `%s` by name but its log could not be read; '
                        'no task was created and a human must confirm the signature'
                        % (name, residual['reference']))
            continue
        if residual is not None:
            gaps.append('job `%s` matches known residual `%s` by name but no registered signature '
                        'was found in its log; treated as a red'
                        % (name, residual['reference']))

        code = task_code(name)
        row = {'job': name, 'kind': kind, 'url': job.get('url'), 'code': code,
               'excerpt': excerpt, 'action': 'unresolved', 'task': '', 'related': []}
        reds.append(row)
        if options.dry_run:
            row['action'] = 'dry-run: would dedupe and create %s' % code
            continue
        try:
            items = runner.json(tt_argv(tt, options.tt_url, options.tt_project, 'search', name,
                                        '--limit', str(SEARCH_LIMIT)))
        except CommandError as error:
            gaps.append('TTenrec search for `%s` failed (%s); no task was written' % (name, error))
            write_failed = True
            continue
        if not isinstance(items, dict) or not isinstance(items.get('items'), list):
            gaps.append('TTenrec search for `%s` returned no item list; no task was written' % name)
            write_failed = True
            continue
        target, how, related = dedupe(name, items['items'], code)
        row['related'] = [str(item.get('code')) for item in related
                          if item is not target and item.get('code')]
        if how == 'closed-code':
            row['action'] = 'blocked: %s exists but is closed; not recreated' % code
            gaps.append('task code %s already exists in a closed state; a human must decide the '
                        'new code' % code)
            continue
        if target is not None:
            target_code = str(target.get('code'))
            row['task'] = target_code
            row['action'] = 'commented on existing %s task (matched by %s)' % (target_code, how)
            text = red_text(run, job, excerpt, 'nightly red observed again')
            try:
                runner.text(tt_argv(tt, options.tt_url, options.tt_project, 'task', 'comment',
                                    target_code, '--nick', TT_ACTOR, '--text', text))
            except CommandError as error:
                row['action'] = 'comment on %s failed' % target_code
                gaps.append('TTenrec comment on %s failed (%s)' % (target_code, error))
                write_failed = True
            continue
        title = 'nightly: %s red %s' % (name, str(run.get('createdAt') or '')[:10])
        description = red_text(run, job, excerpt, 'created by %s' % TT_ACTOR)
        row['action'] = 'created task %s' % code
        row['task'] = code
        try:
            runner.text(tt_argv(tt, options.tt_url, options.tt_project, 'task', 'create', code,
                                '--title', title, '--epoch', TT_EPOCH, '--type', 'bug',
                                '--description', description))
        except CommandError as error:
            row['action'] = 'create %s failed' % code
            gaps.append('TTenrec create of %s failed (%s)' % (code, error))
            write_failed = True

    return render(run, counts, reds, quarantined, residuals, unverified, gaps, options), write_failed


def render(run, counts, reds, quarantined, residuals, unverified, gaps, options):
    """Build the markdown report."""
    mode = ('dry-run (GitHub reads only; no TTenrec call issued)' if options.dry_run
            else 'apply (TTenrec writes enabled)')
    out = ['# Nightly CI triage — run %s' % run.get('databaseId'), '',
           '- run: %s' % run.get('url'),
           '- event: %s, branch: %s, created: %s' % (run.get('event'), run.get('headBranch'),
                                                    run.get('createdAt')),
           '- run conclusion: %s (status %s)' % (run.get('conclusion'), run.get('status')),
           '- mode: %s' % mode,
           '- jobs: %d' % len(run.get('jobs') or []),
           '', '## Summary', '',
           '| classification | jobs |', '| --- | --- |']
    for kind in (*CLASSIFICATIONS, 'other'):
        out.append('| %s | %d |' % (kind, counts.get(kind, 0)))
    out += ['| reds needing a task | %d |' % len(reds),
            '| quarantined, not validated | %d |' % len(quarantined),
            '| known residuals | %d |' % len(residuals),
            '| known residuals, signature unverified | %d |' % len(unverified),
            '', '## Reds and actions taken', '']
    if not reds:
        out.append('No red outside quarantine and registered residuals.')
    else:
        out += ['| job | conclusion | action | task |', '| --- | --- | --- | --- |']
        for row in reds:
            out.append('| %s | %s | %s | %s |' % (row['job'], row['kind'], row['action'],
                                                 row['task'] or '-'))
        for row in reds:
            out += ['', '### %s' % row['job'], '',
                    '- job: %s' % row['url'],
                    '- related open tasks not actioned: %s'
                    % (', '.join(row['related']) or 'none'),
                    '', '```', row['excerpt'] or '(no log excerpt available)', '```']
    out += ['', '## Quarantined, not validated', '']
    if not quarantined:
        out.append('No quarantined job in this run.')
    else:
        out += ['| job | conclusion | registry task | reason |', '| --- | --- | --- | --- |']
        for row in quarantined:
            entry = row['entry']
            out.append('| %s | %s | %s | %s |' % (row['job'], row['kind'],
                                                 entry.get('task') or '-',
                                                 str(entry.get('reason') or '').replace('|', '/')))
        out.append('')
        out.append('Quarantined jobs are never treated as red and never spawn a task.')
    out += ['', '## Known residuals (annotated, no task)', '']
    if not residuals:
        out.append('No registered residual matched in this run.')
    else:
        out += ['| job | conclusion | reference | matched signature |', '| --- | --- | --- | --- |']
        for row in residuals:
            out.append('| %s | %s | %s | `%s` |' % (row['job'], row['kind'],
                                                   row['residual']['reference'], row['matched']))
        for row in residuals:
            out += ['', '### %s' % row['job'], '',
                    '- %s' % row['residual']['note'],
                    '- no task was created or commented for this job.', '',
                    '```', row['excerpt'] or '(no log excerpt available)', '```']
    out += ['', '## Known residuals, signature unverified (no task)', '']
    if not unverified:
        out.append('None.')
    else:
        out += ['| job | conclusion | reference |', '| --- | --- | --- |']
        for row in unverified:
            out.append('| %s | %s | %s |' % (row['job'], row['kind'], row['residual']['reference']))
        out += ['', 'The failing log could not be read, so the registered signature was not '
                    'confirmed. No task was created; verify the job log before treating this as '
                    'a new red.']
    out += ['', '## Data gaps', '']
    out += ['- %s' % gap for gap in gaps] or ['- none']
    return '\n'.join(out) + '\n'


def resolve_prefix(explicit, env_name, default):
    if explicit:
        return explicit.split()
    from_env = os.environ.get(env_name)
    if from_env:
        return from_env.split()
    return list(default)


def tt_default_prefix():
    """Use the workstation ``rtk proxy tt`` wrapper when it exists."""
    return ['rtk', 'proxy', 'tt'] if shutil.which('rtk') else ['tt']


def parse_args(argv):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--dry-run', action='store_true',
                        help='GitHub reads only: print the report without any TTenrec call')
    parser.add_argument('--run-id', help='triage this run id instead of the latest scheduled run')
    parser.add_argument('--quarantine', default=str(QUARANTINE_PATH),
                        help='quarantine registry path (default: %(default)s)')
    parser.add_argument('--tt-url', default=os.environ.get('VOICE_TT_URL', TT_URL_DEFAULT))
    parser.add_argument('--tt-project', default=os.environ.get('VOICE_TT_PROJECT',
                                                               TT_PROJECT_DEFAULT))
    parser.add_argument('--tt-cmd', help='TTenrec command prefix, e.g. "rtk proxy tt"')
    parser.add_argument('--gh-cmd', help='GitHub CLI command prefix, default "gh"')
    options = parser.parse_args(argv)
    options.tt_cmd = resolve_prefix(options.tt_cmd, 'VOICE_NIGHTLY_TT_CMD', tt_default_prefix())
    options.gh_cmd = resolve_prefix(options.gh_cmd, 'VOICE_NIGHTLY_GH_CMD', ['gh'])
    return options


def main(argv=None):
    options = parse_args(sys.argv[1:] if argv is None else argv)
    try:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    except (AttributeError, ValueError):
        pass
    report, write_failed = triage(options, Runner())
    sys.stdout.write(report)
    return 1 if write_failed else 0


if __name__ == '__main__':
    raise SystemExit(main())
