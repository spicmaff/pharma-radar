"""Bounded read-only projection of saved query search receipts.

No I/O, runtime imports, acquisition, clinical calculations, or completeness score.
Counts belong to the whole query before candidate selection. Overlapping provider
lanes are never added together. A catalog entry or URL is not source integration.
"""
import math
from itertools import islice
import re

SCHEMA = 'dossier-search-coverage/1'
SCOPE = 'whole_query_before_candidate_selection'
MAX_SOURCES = 64
MAX_LANES = 128
MAX_LEGACY_CHANNELS = 64
MAX_NOTICES = 6
MAX_TEXT = 400
MAX_IDENTIFIER_ITEMS = 10000
MAX_INTEGER = 9007199254740991
_LANE_DENOMINATOR = 'Provider query hits; overlapping lanes are not additive'
_PARTITION_DENOMINATOR = 'Partition parent diagnostic; do not add to disjoint children'
_COUNT_KEYS = ('records_observed', 'unique_records', 'duplicates_collapsed')
_LANE_COUNTS = ('found', 'processed', 'parsed', 'unique_parsed', 'duplicate_hits', 'excluded', 'remaining', 'pages')
_SOURCE_COUNTS = ('unique_records', 'observed_record_versions', 'lanes', 'raw_processed', 'excluded', 'pages',
                  'unknown_total_lanes', 'complete_lanes')
_PROFILE_COUNTS = ('pages', 'page_size', 'requests', 'followups', 'citations', 'fulltexts')
_ENRICHMENT_COUNTS = ('citation_seeds_available', 'citation_seeds_scheduled', 'remaining_citation_seeds',
                      'open_fulltext_seeds_available', 'open_fulltext_seeds_scheduled', 'remaining_open_fulltext_seeds')


def _dict(value):
    return value if type(value) is dict else {}


def _count(value):
    return value if type(value) is int and 0 <= value <= MAX_INTEGER else None


def _bool(value):
    return value if type(value) is bool else None


def _number(value):
    if type(value) not in (int, float) or not 0 <= value <= MAX_INTEGER or not math.isfinite(value):
        return None
    return value


class _Projection:
    def __init__(self):
        self.truncated = {}
        self.warnings = []

    def text(self, value, limit=MAX_TEXT):
        if type(value) is not str or not value:
            return None
        if len(value) > limit:
            self.truncated['text_fields'] = True
        return ' '.join(value[:limit].split()) or None

    def rows(self, value, limit, field):
        if type(value) is not list:
            return []
        if len(value) > limit:
            self.truncated[field] = True
        return [(i, row) for i, row in enumerate(value[:limit]) if type(row) is dict]

    def notices(self, value, field):
        if type(value) is not list:
            return []
        if len(value) > MAX_NOTICES:
            self.truncated[field] = True
        return [s for item in value[:MAX_NOTICES] if (s := self.text(item)) is not None]

    def counts(self, value, field):
        rows = _dict(value)
        if len(rows) > MAX_SOURCES:
            self.truncated[field] = True
        out = {}
        for key in islice(rows, MAX_SOURCES):
            name = self.text(key, 80)
            if name is not None:
                out[name] = _count(rows[key])
        return out

    def warn(self, text):
        if text not in self.warnings and len(self.warnings) < 16:
            self.warnings.append(text)


def _identifier_count(value, projection, field):
    if type(value) is not list:
        return None
    if len(value) > MAX_IDENTIFIER_ITEMS:
        projection.truncated[field] = True
        return None
    if any(type(x) is not str or not re.fullmatch(r'[1-9][0-9]{0,11}', x) for x in value):
        projection.warn('Publication identifier counts contain an unsupported value; their count is unknown.')
        return None
    return len(value)


def _publication_screening(question, projection):
    evidence = _dict(question.get('publication_evidence'))
    acquisition = _dict(evidence.get('acquisition'))
    if evidence.get('schema') != 'primary-publication-evidence/1' or acquisition.get('schema') != 'primary-publication-acquisition/1':
        return None
    def records(key):
        value = evidence.get(key)
        if type(value) is not list or len(value) > MAX_IDENTIFIER_ITEMS:
            return None
        return len(value) if all(type(row) is dict for row in value) else None
    return dict(
        schema=acquisition['schema'], status=projection.text(acquisition.get('status'), 80),
        selected_identifier_count=_identifier_count(acquisition.get('selected_pmids'), projection, 'selected_pmids'),
        deferred_identifier_count=_identifier_count(acquisition.get('deferred_pmids'), projection, 'deferred_pmids'),
        accepted_record_count=records('accepted'), held_record_count=records('held'),
        conflicting_candidate_count=len(acquisition['conflicting_candidates']) if type(acquisition.get('conflicting_candidates')) is list else None,
        network_requests=_count(acquisition.get('network_requests')), cache_hit=_bool(acquisition.get('cache_hit')),
        deferred_status=projection.text(acquisition.get('deferred_status')),
        provenance=dict(input_path='/publication_evidence/acquisition'),
        count_semantics='Saved acquisition identifiers and admission records; selected is not necessarily processed, deferred is unknown evidence, held is not negative efficacy.')


def _legacy_channels(question, projection):
    result = []
    fields = ('total', 'loaded', 'requested', 'results_total', 'results_loaded', 'updates_loaded',
              'first_total', 'first_loaded', 'cells_total', 'cells_loaded', 'pages', 'failed',
              'version_excluded', 'indication_excluded', 'retries')
    for key in ('source_coverage', 'coverage'):
        for index, row in projection.rows(question.get(key), MAX_LEGACY_CHANNELS, key):
            result.append(dict(
                source=projection.text(row.get('source'), 100), channel=projection.text(row.get('channel'), 80),
                country=projection.text(row.get('country'), 80), scope=projection.text(row.get('scope'), 120),
                status=projection.text(row.get('status'), 80), mode=projection.text(row.get('mode'), 40),
                found=None, processed=None, excluded=None, remaining=None,
                recorded_counts={name: _count(row.get(name)) for name in fields if name in row},
                reasons=projection.notices(row.get('reasons'), key + '_reasons'),
                truncated=_bool(row.get('truncated')),
                count_semantics='Legacy field names retained. No mapping of total/loaded to generic query-hit coverage is inferred.',
                provenance=dict(input_path='/' + key + '/' + str(index))))
    return result


def build_search_coverage(question, *, question_sha256=None):
    """Project saved counters only; a supplied SHA is a caller-bound file receipt.

    Unknown and malformed counters become null. Unsupported schemas do not grant
    known counter semantics. Query text, source bodies, URL fields, credentials, cursors,
    database paths, candidate records and model output are not copied.
    """
    if question_sha256 is not None and (type(question_sha256) is not str or
            re.fullmatch(r'[a-fA-F0-9]{64}', question_sha256) is None):
        raise ValueError('question_sha256 must be a SHA-256 hex receipt or None')
    question = _dict(question)
    p = _Projection()
    integrated = _dict(question.get('integration_research'))
    inventory = _dict(_dict(question.get('source_inventory')).get('retrieval_coverage'))
    evidence = _dict(question.get('retrieval_evidence'))
    known_integration = integrated.get('schema') == 'integrated-research/1'
    known_inventory = inventory.get('schema') == 'retrieval-coverage/1'
    known_evidence = (evidence.get('schema') == 'retrieval-evidence-candidates/1'
                      and evidence.get('retrieval_schema') == 'retrieval-coverage/1')
    candidates = []
    if known_integration and type(integrated.get('coverage')) is list:
        candidates.append(('/integration_research/coverage', integrated['coverage']))
    if known_inventory and type(inventory.get('streams')) is list:
        candidates.append(('/source_inventory/retrieval_coverage/streams', inventory['streams']))
    if known_evidence and type(evidence.get('coverage')) is list:
        candidates.append(('/retrieval_evidence/coverage', evidence['coverage']))
    lane_path, lane_rows = candidates[0] if candidates else (None, [])
    # Three saved projections can refer to the same lanes; never concatenate them.
    if len(candidates) > 1:
        p.warn('Repeated saved coverage projections are not added; the first supported receipt is used.')
    if integrated and not known_integration:
        p.warn('Unsupported integration receipt schema; its numerical counters are not projected.')
    if inventory and not known_inventory:
        p.warn('Unsupported source inventory schema; a catalog is not proof of source access.')

    lanes = []
    for index, row in p.rows(lane_rows, MAX_LANES, 'lanes'):
        denominator = row.get('denominator')
        counters_known = denominator in (_LANE_DENOMINATOR, _PARTITION_DENOMINATOR)
        if not counters_known:
            p.warn('Some lanes have no recognized denominator; their numeric coverage is unknown.')
        item = dict(
            id=p.text(row.get('id'), 120), source=p.text(row.get('source'), 100),
            stage=p.text(row.get('stage'), 80), mode=p.text(row.get('mode'), 80),
            status=p.text(row.get('status'), 80),
            **{name: _count(row.get(name)) if counters_known else None for name in _LANE_COUNTS},
            complete=_bool(row.get('complete')), denominator=p.text(denominator),
            counter_semantics='provider_query_hits_overlap_not_additive' if denominator == _LANE_DENOMINATOR else
                              'partition_parent_not_additive' if denominator == _PARTITION_DENOMINATOR else 'unknown',
            source_version=p.text(row.get('source_version') or row.get('version'), 120),
            has_next_cursor=row.get('next_cursor') is not None,
            warnings=p.notices(row.get('warnings'), 'lane_warnings'), errors=[],
            exclusion_reasons=p.counts(row.get('exclusion_reasons'), 'exclusion_reasons') if counters_known else {},
            provenance=dict(input_path=lane_path + '/' + str(index)))
        for _, error in p.rows(row.get('errors'), MAX_NOTICES, 'lane_errors'):
            item['errors'].append(dict(category=p.text(error.get('category'), 80),
                message=p.text(error.get('message')), status=_count(error.get('status')),
                retryable=_bool(error.get('retryable')), at=p.text(error.get('at'), 80)))
        lanes.append(item)

    source_rows, source_path = [], None
    if known_integration and type(integrated.get('sources')) is list:
        source_rows, source_path = integrated['sources'], '/integration_research/sources'
    elif known_inventory and type(inventory.get('sources')) is list:
        source_rows, source_path = inventory['sources'], '/source_inventory/retrieval_coverage/sources'
    sources = []
    for index, row in p.rows(source_rows, MAX_SOURCES, 'sources'):
        # The engine's complete source-summary shape distinguishes receipts from
        # superficially similar catalog/link records inside a supported envelope.
        summary_known = all(name in row for name in ('unique_records', 'raw_processed', 'lanes', 'states'))
        sources.append(dict(
            source=p.text(row.get('source'), 100), status=p.text(row.get('status'), 80),
            **{name: _count(row.get(name)) if summary_known else None for name in _SOURCE_COUNTS},
            found=None, remaining=None, states=p.counts(row.get('states'), 'source_states') if summary_known else {},
            source_version=p.text(row.get('source_version') or row.get('version'), 120),
            counter_semantics=('distinct_source_ids_and_saved_processing_occurrences; source totals across overlapping queries are not inferred'
                               if summary_known else 'unknown'),
            provenance=dict(input_path=source_path + '/' + str(index))))
        if not summary_known:
            p.warn('A source entry lacks the query-summary contract; access and count semantics are unknown.')

    raw_counts = _dict(integrated.get('counts')) if known_integration else {}
    counts = {key: _count(raw_counts.get(key)) for key in _COUNT_KEYS}
    if not raw_counts and known_inventory:
        counts['unique_records'] = _count(inventory.get('unique_records'))
    counts['kinds'] = p.counts(raw_counts.get('kinds'), 'record_kinds')
    counts['semantics'] = 'Retrieval record identities and processing observations, not independent trials, validation, or world recall.'
    limits = _dict(integrated.get('limits')) if known_integration else {}
    profile = _dict(limits.get('profile'))
    projected_limits = {name: _count(profile.get(name)) for name in _PROFILE_COUNTS}
    projected_limits['seconds'] = _number(profile.get('seconds'))
    projected_limits['provenance'] = dict(input_path='/integration_research/limits/profile' if profile else None)
    remaining = _dict(limits.get('remaining'))
    enrichment = {name: _count(remaining.get(name)) for name in _ENRICHMENT_COUNTS}
    enrichment['semantics'] = 'Available/scheduled seed records, not documents fetched or claims validated.'
    enrichment['provenance'] = dict(input_path='/integration_research/limits/remaining' if remaining else None)
    legacy = _legacy_channels(question, p)
    screening = _publication_screening(question, p)
    qspec, params = _dict(question.get('query_spec')), _dict(question.get('params'))
    is_recorded = bool(lanes or sources or legacy or screening or raw_counts or
                       (known_integration and integrated.get('status')) or
                       (known_inventory and inventory.get('status')))
    return dict(
        schema=SCHEMA, status='recorded' if is_recorded else 'not_recorded', scope=SCOPE,
        question_id=p.text(question.get('id'), 120),
        question_sha256=question_sha256.lower() if question_sha256 is not None else None,
        recorded_status=p.text(integrated.get('status') if known_integration else inventory.get('status') if known_inventory else None, 80),
        as_of=p.text(inventory.get('as_of') if known_inventory else None, 80),
        cutoff=p.text(qspec.get('end') or params.get('end'), 40),
        requested_mode=p.text(integrated.get('requested_mode') if known_integration else question.get('speed'), 40),
        counts=counts, sources=sources, lanes=lanes, legacy_channels=legacy,
        limits=projected_limits, enrichment=enrichment, publication_screening=screening,
        world_recall=None, candidate_coverage=None, independent_source_check_performed=False,
        provenance=dict(origin='saved_question', verification='recorded_not_replayed',
                        receipt_hash_basis='caller_supplied_original_question_bytes' if question_sha256 else 'not_supplied',
                        source_schema='retrieval-coverage/1' if lane_path else None, input_path=lane_path),
        projection=dict(truncated=dict(p.truncated), limits=dict(max_sources=MAX_SOURCES, max_lanes=MAX_LANES,
                        max_legacy_channels_per_collection=MAX_LEGACY_CHANNELS, max_notices=MAX_NOTICES, max_text=MAX_TEXT)),
        warnings=p.warnings,
        limitations=[
            'Whole query before candidate selection; this is not coverage of the selected candidate.',
            'Provider query lanes can overlap. Remaining hits and source counts must not be added as independent records.',
            'A missing counter is unknown, not zero. Catalog URLs do not establish database integration.',
            'Saved receipts are displayed without network access, source replay, new model work, or scientific validation.'])
