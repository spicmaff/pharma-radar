"""Deterministic historical document admission worker. Its only input is JSON stdin."""

import datetime as dt
import hashlib
import json
import re
import sys


DATE = re.compile(r'^\d{4}-\d{2}-\d{2}$')
SOURCE_ID = re.compile(r'^P\d{2}$')
CASE_ID = re.compile(r'^EV[1-8]$')
TASK = 'Assess which supplied document versions were available by the stated cutoff.'
FIELDS = {'case_id', 'task', 'cutoff', 'max_document_reads', 'sources'}
POINTER = {'source_id', 'snapshot'}
SNAPSHOT = {'content_utf8', 'sha256', 'available_at_lower_utc', 'available_at_upper_utc', 'availability_attested'}


def keys(record, expected):
    if not isinstance(record, dict) or set(record)!=expected:
        raise ValueError('Unexpected public schema')


def utc(value):
    if not isinstance(value, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?Z',value):
        raise ValueError('Expected a UTC timestamp')
    return dt.datetime.fromisoformat(value[:-1]+'+00:00')


def adjudicate(packet):
    keys(packet, FIELDS)
    if not CASE_ID.fullmatch(packet['case_id']) or packet['task'] != TASK or not DATE.fullmatch(packet['cutoff']):
        raise ValueError('Invalid event, neutral task or cutoff')
    cutoff = dt.datetime.combine(dt.date.fromisoformat(packet['cutoff']), dt.time.max, dt.timezone.utc)
    budget = packet['max_document_reads']
    sources = packet['sources']
    if type(budget) is not int or budget<0 or not isinstance(sources,list) or len(sources)>100:
        raise ValueError('Invalid read budget or source list')
    admitted = []
    denied = []
    seen = set()
    for record in sources:
        keys(record,POINTER)
        sid, version = record['source_id'], record['snapshot']
        if not SOURCE_ID.fullmatch(sid) or sid in seen:
            raise ValueError('Invalid or duplicate pointer')
        seen.add(sid)
        reason = None
        if version is None:
            reason = 'no_frozen_version_or_verified_availability'
        else:
            keys(version, SNAPSHOT)
            if version['availability_attested'] is not True:
                reason = 'availability_unverified'
            elif not isinstance(version['content_utf8'],str) or not version['content_utf8'].strip():
                reason = 'missing_snapshot_content'
            elif hashlib.sha256(version['content_utf8'].encode()).hexdigest() != version['sha256']:
                reason = 'snapshot_hash_mismatch'
            else:
                lower, upper = utc(version['available_at_lower_utc']), utc(version['available_at_upper_utc'])
                if lower > upper:
                    reason = 'inverted_time_bounds'
                elif upper > cutoff:
                    reason = 'availability_interval_after_cutoff'
                elif len(admitted)>=budget:
                    reason = 'document_budget_exhausted'
        if reason:
            denied.append({'source_id':sid,'reason':reason})
        else:
            admitted.append({'source_id':sid,'sha256':version['sha256']})
    return {'event':packet['case_id'],'cutoff':packet['cutoff'],'status':'admissible_for_review' if admitted else 'not_evaluable',
            'allowed_source_ids':[r['source_id'] for r in sources],'admitted':admitted,'excluded':denied,
            'read_units':len(admitted),'max_document_reads':budget,'scientific_claims':[]}


def read_stdin_only(event, args):
    if event=='open' or event.startswith(('socket.','subprocess.','os.system','os.spawn','os.exec','os.listdir','os.scandir','ctypes.')):
        raise PermissionError('This worker consumes only the supplied JSON')


if __name__ == '__main__':
    # Install after imports. This is I/O confinement for this fixed evaluator-owned program.
    sys.addaudithook(read_stdin_only)
    packets=json.load(sys.stdin)
    if not isinstance(packets,list) or len(packets)>100:
        raise ValueError('Invalid event batch')
    print(json.dumps([adjudicate(p) for p in packets],ensure_ascii=False))
