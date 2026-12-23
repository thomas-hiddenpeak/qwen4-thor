/** Check the approved MODEL.md title after readToolFollowup or recoverToolFollowup.
 * Supply the independently retained ProjectRecords.read result. No file or network access.
 */
import {isDeepStrictEqual as same} from 'node:util';
import {parseJson, ProtocolError} from './chat_client.mjs';
import {responseStructuredText} from '../../serve_responses/stream_client.mjs';

export class ProjectTitleMismatch extends Error {}

function requireMatch(ok) {
  if (!ok) throw new ProjectTitleMismatch('Project title or read evidence does not match');
}

function parse(text) {
  requireMatch(typeof text === 'string' && text.length <= 256 * 1024);
  try {
    return parseJson(text, {exactNumbers: true});
  } catch (error) {
    if (!(error instanceof ProtocolError)) throw error;
    throw new ProjectTitleMismatch('Invalid project record JSON', {cause: error});
  }
}

// Use retrievalInclude: [] for an ID lookup. The follow-up reader must already
// have verified every input page. A refusal has no publishable title.
export function verifiedProjectTitle(reply, {submitted, review, record, retrievalInclude, bindings}) {
  const proposal = review?.proposal;
  requireMatch(review?.approve === true && proposal?.type === 'mcp_approval_request' &&
    same(Object.keys(review).sort(), Object.hasOwn(review, 'reason') ?
      ['approve', 'proposal', 'reason'] : ['approve', 'proposal']) &&
    same(Object.keys(proposal).sort(), ['arguments', 'id', 'name', 'server_label', 'type']) &&
    typeof proposal.id === 'string' && proposal.id && proposal.server_label === 'project' &&
    proposal.name === 'read_project_record');
  const path = 'docs/MODEL.md';
  const args = {path, start_line: 1, line_count: 3};
  requireMatch(same(parse(proposal.arguments), args));
  const decisions = submitted.input.filter(item => item.type === 'mcp_approval_response');
  const [decision] = decisions;
  requireMatch(decisions.length === 1 && decision.approve === true &&
    decision.approval_request_id === proposal.id &&
    (!Object.hasOwn(decision, 'request_id') || decision.request_id === proposal.id) &&
    Object.hasOwn(decision, 'reason') === Object.hasOwn(review, 'reason') &&
    same(decision.reason, review.reason));

  // Retain the same toolFollowupBindings used for the verified operation.
  if (bindings != null) {
    requireMatch(Object.keys(bindings).every(k => ['toolHistory','mcpApprovalRequests','promptVersion'].includes(k)) &&
      bindings.toolHistory && typeof bindings.toolHistory === 'object' && !Array.isArray(bindings.toolHistory) &&
      same(bindings.mcpApprovalRequests,[proposal]));
  }
  if (submitted.prompt != null) requireMatch(bindings?.promptVersion != null);
  const text = responseStructuredText(reply, {request: submitted, retrievalInclude,
    mcpApprovalRequests: [proposal], toolHistory:bindings?.toolHistory, promptVersion:bindings?.promptVersion});
  if (text === null) return null;

  const calls = reply.output.filter(item => item.type === 'mcp_call' &&
    item.approval_request_id === proposal.id);
  const [call] = calls;
  requireMatch(calls.length === 1 && call.status === 'completed' && call.error == null &&
    call.name === proposal.name && call.server_label === proposal.server_label &&
    same(parse(call.arguments), args));
  const result = parse(call.output);
  requireMatch(result?.isError === false && record?.ok === true &&
    same(result.structuredContent, record));
  const link = {type: 'resource_link', uri: 'project://' + path, name: path, mimeType: 'text/plain'};
  const parts = result.content;
  requireMatch(Array.isArray(parts) && parts.length === 2 && same(parts[1], link) &&
    parts[0]?.type === 'text' && same(parse(parts[0].text), record));

  const {source} = record;
  const citation = '[' + path + ':L1-L3]';
  requireMatch(source?.path === path && source.start_line === 1 && source.end_line === 3 &&
    source.citation === citation && source.truncated === false &&
    typeof source.sha256 === 'string' && /^[0-9a-f]{64}$/.test(source.sha256) &&
    typeof source.text === 'string');
  const [heading] = source.text.split('\n', 1);
  requireMatch(heading.startsWith('1: # ') && heading.slice(5).trim());
  const expected = {title: heading.slice(5), citation};
  requireMatch(same(parse(text), expected));
  return expected;
}
