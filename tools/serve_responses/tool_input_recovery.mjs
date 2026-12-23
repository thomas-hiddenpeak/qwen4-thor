/** Reconcile a Responses follow-up by ID, stream checkpoint or replay-only key. */
import {isDeepStrictEqual} from 'node:util';
import {ResponsePending, ResponseStreamCursor, ResponseStreamError, ResponseStreamProtocolError,
  mcpPageItem, originalResult, readResponseResource, recoverStoredResponse, resolveRegisteredCalls, resumeStoredResponse,
  registeredLiteral, registeredSearchType, reviewFollowupDecisions, validateRegisteredPublicCatalog, validateRegisteredPublicTools,
  snapshotToolHistory, verifyFollowupSubmission,
  responseToolOutputs, retrieveStoredResponse, verifiedResponseToolSubmission} from './stream_client.mjs';
import {InputPageError, pinOperationDefaults, readResponseInputPage} from './write_client.mjs';

const itemId = id => typeof id === 'string' && id.length > 0 && id.length <= 128 && !/[^\w-]/.test(id);
const owner = item => typeof item?.conversation === 'string' ? item.conversation : item?.conversation?.id;
const reference = row => row?.type === 'item_reference' || (row?.type == null && !row?.role);

function publicTools(tools, top = true) {
  // Project declarations only. Property names inside schemas are public.
  for (const tool of tools) {
    if (top && tool.type === 'function') {
      tool.parameters ??= null;
      tool.strict ??= null;
    } else if (tool.type === 'namespace' && Array.isArray(tool.tools)) {
      publicTools(tool.tools, false);
    } else if (tool.type === 'mcp') {
      delete tool.authorization;
      delete tool.headers;
    } else if (tool.type === 'shell' || tool.type === 'code_interpreter') {
      const box = tool.type === 'shell' ? tool.environment : tool.container;
      const policy = box?.network_policy, secrets = policy?.domain_secrets;
      if (secrets != null && !(Array.isArray(secrets) && !secrets.length)) delete policy.domain_secrets;
    }
  }
}

function inputRow(source, saved) {
  // CanonicalItem followed by ProjectStoredItem(kInputList), including
  // custom status fields which a conversation item page can omit.
  const row = snapshotToolHistory(source);
  const kind = row.type ??= 'message';
  row.id = saved.id;
  if (['message','function_call','function_call_output','custom_tool_call','custom_tool_call_output',
    'computer_call_output','tool_search_call','tool_search_output','shell_call','shell_call_output'].includes(kind)) {
    row.status ??= 'completed';
  }
  if (kind === 'function_call_output') {
    for (const k of ['name','namespace']) if (row[k] == null) delete row[k];
  } else if (kind === 'message') {
    if (typeof row.content === 'string') row.content = [{type:'input_text',text:row.content}];
    for (const part of row.content) {
      if (part.type === 'input_image' && Object.hasOwn(part,'image_url')) part.image_url = null;
      if (part.type === 'output_text') part.logprobs = [];
    }
  } else if (kind === 'tool_search_call' || kind === 'tool_search_output') {
    row.execution ??= 'client';
    row.call_id ??= null;
  } else if (kind === 'shell_call') {
    row.environment ??= null;
    row.action.max_output_length ??= null;
    row.action.timeout_ms ??= null;
  } else if (kind === 'shell_call_output') {
    row.max_output_length ??= null;
  } else if (kind === 'computer_call_output') {
    if (row.acknowledged_safety_checks == null) delete row.acknowledged_safety_checks;
    delete row.output.image_url;
  } else if (kind === 'mcp_approval_response' && !Object.hasOwn(row,'request_id')) {
    row.request_id = row.approval_request_id;
  } else if (kind === 'local_shell_call_output' && !Object.hasOwn(row,'call_id')) {
    row.call_id = row.id;
  }
  if (['additional_tools','tool_search_output'].includes(kind) && Array.isArray(row.tools)) publicTools(row.tools);
  const mask = {file_search_call:'results', web_search_call:'results',
    code_interpreter_call:'outputs', reasoning:'encrypted_content'};
  if (Object.hasOwn(mask,kind) && Object.hasOwn(row,mask[kind])) row[mask[kind]] = null;
  if (kind === 'web_search_call' && row.action) delete row.action.sources;
  return row;
}

function registeredTools(tools, invalid, id, nested=false, allowSearch=false, local=false) {
  let actions;
  if (!nested) actions = validateRegisteredPublicTools(tools,id,allowSearch,local);
  else if (!Array.isArray(tools) || tools.length > 128) invalid();
  for (const tool of tools) {
    if (!nested && (tool?.type === 'mcp' || Object.hasOwn(actions,tool?.type) || registeredSearchType(tool?.type))) continue;
    if (allowSearch && tool?.type === 'tool_search') {
      if (Object.keys(tool).some(k => !['type','execution','description','parameters'].includes(k)) ||
          (Object.hasOwn(tool,'execution') && !['server','client'].includes(tool.execution)) ||
          (tool.description != null && typeof tool.description !== 'string') ||
          (tool.parameters != null && (typeof tool.parameters !== 'object' || Array.isArray(tool.parameters)))) invalid();
      allowSearch = false;
      continue;
    }
    if (typeof tool?.name !== 'string' || tool.name.length === 0 || Buffer.byteLength(tool.name) > 256 ||
        /[\uD800-\uDFFF]/u.test(tool.name) || Object.hasOwn(tool,'authorization') || Object.hasOwn(tool,'headers')) invalid();
    if (!nested && tool.type === 'namespace') registeredTools(tool.tools,invalid,id,true);
    else if (!['function','custom'].includes(tool.type)) invalid();
  }
}

// Match PromptRegistry::Expand's input prefix from the retained definition.
// A template never supplies permission to execute a tool or approve a call.
function promptPrefix(request, version, invalid, history, id, multiAgent, materialize = false) {
  if (['prompt_version','promptVersion','parent_prompt_version','parentPromptVersion',
    'followup_prompt_items','followupPromptItems',
    'followup_prompt_version','followupPromptVersion'].some(key => Object.hasOwn(request,key))) invalid();
  const ref = request.prompt;
  if (ref == null && version == null) return [[],{}];
  const object = value => value != null && typeof value === 'object' && !Array.isArray(value);
  if (!object(ref) || !object(version) || version.object !== 'prompt.version' ||
      !itemId(ref.id) || version.id !== ref.id || typeof version.version !== 'string' ||
      !/^[1-9][0-9]{0,8}$/.test(version.version) ||
      (ref.version != null && ref.version !== version.version)) invalid();
  const {definition} = version;
  if (!object(definition) || (definition.api !== undefined && definition.api !== 'responses') ||
      !object(definition.request)) invalid();
  const {variables:types} = definition, variables = ref.variables ?? {}, settings = {...definition.request};
  const fields = new Set(['model','instructions','input','reasoning','text','tools','tool_choice',
    'parallel_tool_calls','temperature','top_p','top_logprobs','max_output_tokens','max_tool_calls',
    'truncation','include','context_management','prompt_cache_key','prompt_cache_retention',
    'prompt_cache_options','moderation','access_programs']);
  if (Object.keys(settings).some(key => !fields.has(key))) invalid();
  if (!object(types) || !object(variables) || Object.keys(types).length > 64 ||
      Object.keys(types).length !== Object.keys(variables).length) invalid();
  const used = new Set();
  let remaining = 192 << 20;
  function expand(text) {
    if (typeof text !== 'string') invalid();
    const parts = [];
    function append(value) {
      const part = typeof value === 'string' ? {type:'input_text',text:value} : value;
      remaining -= Buffer.byteLength(JSON.stringify(part));
      if (remaining < 0 || parts.length >= 1024) invalid();
      parts.push(part);
    }
    let start = 0;
    while (start < text.length) {
      const opening = text.indexOf('{{',start);
      if (opening < 0) {
        append(text.slice(start));
        break;
      }
      if (opening > start) append(text.slice(start,opening));
      const closing = text.indexOf('}}',opening+2);
      if (closing < 0) invalid();
      let left = opening+2, right = closing;
      while (left < right && text[left] === ' ') ++left;
      while (right > left && text[right-1] === ' ') --right;
      const name = text.slice(left,right);
      if (!Object.hasOwn(types,name) || !Object.hasOwn(variables,name)) invalid();
      used.add(name);
      const value = variables[name], kind = types[name];
      if (!(kind === 'string' && typeof value === 'string' ||
            ['input_text','input_image','input_file'].includes(kind) && object(value) && value.type === kind)) invalid();
      append(value);
      start = closing+2;
    }
    if (!parts.length) append('');
    return parts;
  }
  if (settings.instructions != null) {
    const rendered = expand(settings.instructions);
    for (const part of rendered) {
      if (part.type !== 'input_text' || Object.hasOwn(part,'prompt_cache_breakpoint') ||
          typeof part.text !== 'string') invalid();
    }
    settings.instructions = rendered.map(p => p.text).join('');
  }
  const items = typeof settings.input === 'string' ? [{role:'user',content:settings.input}] : (settings.input ?? []);
  if (!Array.isArray(items) || items.length > 512) invalid();
  const prefix = items.map(row => {
    // References are resolved after rendering. Stored text is literal.
    if (object(row) && reference(row)) return row;
    // Non-message items stay literal. The shared reader validates the original and its ID.
    if (object(row) && registeredLiteral(row.type)) return row;
    if (object(row) && row.type === 'additional_tools') {
      if (row.role !== 'developer' || Object.keys(row).some(k => !['type','id','role','tools'].includes(k))) invalid();
      return row;
    }
    if (!object(row) || (row.type !== undefined && row.type !== 'message') ||
        !['system','developer','user','assistant'].includes(row.role)) invalid();
    const content = typeof row.content === 'string' ? [{type:'input_text',text:row.content}] : row.content;
    if (!Array.isArray(content)) invalid();
    const parts = [];
    for (const part of content) {
      if (!object(part)) invalid();
      if (part.type === 'input_text') {
        if (Object.keys(part).some(k => !['type','text','prompt_cache_breakpoint'].includes(k))) invalid();
        const expanded = expand(part.text);
        if (Object.hasOwn(part,'prompt_cache_breakpoint')) {
          const last = expanded.at(-1), boundary = part.prompt_cache_breakpoint;
          if (Object.hasOwn(last,'prompt_cache_breakpoint') &&
              !isDeepStrictEqual(last.prompt_cache_breakpoint,boundary)) invalid();
          expanded[expanded.length-1] = {...last,prompt_cache_breakpoint:boundary};
        }
        parts.push(...expanded);
      } else parts.push(part);
      if (parts.length > 1024) invalid();
    }
    return {...row,content:parts};
  });
  if (used.size !== Object.keys(types).length) invalid();
  // Apply identical follow-up restrictions after resolving references.
  validateRegisteredPublicCatalog(definition,id);
  const checkTools = (tools,local) => registeredTools(tools,invalid,id,false,false,local);
  return [resolveRegisteredCalls(prefix,request,history,id,{materialize,checkTools,multiAgent,defaults:settings}),settings];
}

function reader(client) {
  // Pin the current static key explicitly. SDK copies can otherwise restore
  // an earlier setting when the application has rotated its credentials.
  if (typeof client.apiKey !== 'string' || !client.apiKey || typeof client._options?.apiKey === 'function' ||
      client._workloadIdentityAuth != null || client._provider != null) {
    throw new TypeError('Expected a static SDK client for this operation');
  }
  function pin(parent, copy) {
    if (!copy || copy === client || copy === parent ||
        ['apiKey','baseURL','project','organization'].some(k => copy[k] !== parent[k])) {
      throw new TypeError('Expected a private SDK copy for the same operation');
    }
    pinOperationDefaults(parent, copy);
    return copy;
  }
  const scoped = pin(client, client.withOptions({maxRetries:0,apiKey:client.apiKey}));
  // The separately shipped stream reader also creates a disposable SDK
  // copy for the initial lookup. Keep it on the same defaults as every page.
  const derive = scoped.withOptions?.bind(scoped);
  if (derive) scoped.withOptions = options => pin(scoped, derive(options));
  return scoped;
}

// Resolve implicit results in the private parent request before validating
// its new calls. No later call, result or GET can disambiguate an earlier one.
function bindParentTargets(request, history, prefix, invalid) {
  const rows = request.input;
  // Known result IDs use retained originals. Only infer a brand new result.
  const inferred = row => row?.type === 'function_call_output' && row.call_id == null && row.id == null;
  if (!Array.isArray(rows) || !rows.some(inferred)) return;
  const start = (history?.inherited?.items?.length ?? 0) + (history?.sealed_prefix?.items?.length ?? 0);
  if (!Number.isInteger(start) || start < 0 || start + rows.length > prefix.length ||
      request.prompt != null || request.session != null || request.agent != null) invalid();
  const pending = new Map(), seen = new Set();
  const short = value => typeof value === 'string' && value.length > 0 &&
    !/[\uD800-\uDFFF]/u.test(value) && Buffer.byteLength(value) <= 256;
  const name = value => short(value) && !/[\x00-\x1f\x7f<>]/u.test(value);
  const caller = row => {
    if (row.caller == null || isDeepStrictEqual(row.caller,{type:'direct'})) return null;
    if (row.caller.type !== 'program' || Object.keys(row.caller).length !== 2 ||
        !short(row.caller.caller_id)) invalid();
    return row.caller.caller_id;
  };
  const last = start + rows.findLastIndex(inferred);
  for (let i=0; i<=last; ++i) {
    const row = prefix[i], key = row?.call_id;
    if (!row || reference(row) || row.type === 'compaction' ||
        (row.type === 'reasoning' && row.encrypted_content != null)) invalid();
    if (i >= start && inferred(rows[i-start])) {
      const source = rows[i-start];
      if (row.type !== 'function_call_output') invalid();
      const matches = [...pending.values()].filter(call => caller(call) === caller(source) &&
        (source.name == null || source.name === call.name) &&
        (source.namespace == null || source.namespace === (call.namespace ?? '')));
      if (matches.length !== 1 || matches[0].call_id !== key) invalid();
      rows[i-start] = {...source,call_id:key};
    }
    if (!['function_call','custom_tool_call','function_call_output'].includes(row.type)) continue;
    if (!short(key)) invalid();
    const owner = caller(row);
    if (row.type === 'function_call_output') {
      if (pending.has(key) && caller(pending.get(key)) !== owner) invalid();
      pending.delete(key);
    } else {
      if (seen.has(key)) invalid();
      seen.add(key);
      if (row.type === 'function_call') {
        if (!name(row.name) || (row.namespace != null && !name(row.namespace)) ||
            !['completed','in_progress','incomplete'].includes(row.status ?? 'completed')) invalid();
        if ((row.status ?? 'completed') === 'completed') pending.set(key,row);
      }
    }
  }
}

function resultPositions(parent, body, original, decisions, invalid, registration) {
  // Decisions occupy real input slots, but do not consume tool call IDs.
  const reviewed = decisions == null ? null : reviewFollowupDecisions(parent,decisions,original,body,registration);
  const pending = new Map((reviewed?.input ?? []).map(row => [row.approval_request_id,row]));
  const positions = [], approvals = new Map();
  for (const [i,item] of body.input.entries()) {
    if (item?.type !== 'mcp_approval_response') {
      positions.push(i);
      continue;
    }
    const key = item.approval_request_id;
    if (item.id != null || !pending.has(key)) invalid();
    const expected = {...pending.get(key),request_id:key};
    // The public input page adds the alias. Optional reasons must still
    // distinguish absence from an empty string and from explicit null.
    if (!isDeepStrictEqual(inputRow(item,{id:null}),{...expected,id:null})) invalid();
    approvals.set(i,expected);
    pending.delete(key);
  }
  if (pending.size) invalid();
  return {positions,approvals,mcpApprovalRequests:reviewed?.mcpApprovalRequests};
}

function confirmedInputs(batches, parent, original, before, fixed, invalid) {
  const confirmedCallIds = [], entries = [];
  if (batches == null) return {confirmedCallIds,entries};
  if (fixed || !Array.isArray(batches) || !batches.length || batches.length > before.items.length) invalid();
  for (const batch of batches) {
    if (!batch || Object.keys(batch).length !== 5 || batch.conversation !== before.conversation) invalid();
    const {receipt,results,submitted,targets} = batch;
    if (!receipt || Object.keys(receipt).length !== 5 || receipt.object !== 'list' || receipt.has_more !== false ||
        !targets || Object.keys(targets).some(k => !['call_ids','stored_items'].includes(k))) invalid();
    const rows = receipt.data;
    if (!Array.isArray(rows) || !rows.length || rows.length > 20 || entries.length + rows.length > before.items.length ||
        rows.some(row => !itemId(row?.id)) || receipt.first_id !== rows[0].id || receipt.last_id !== rows.at(-1).id) invalid();
    // Confirm this write against the original calls, independent results and
    // conversation receipt before using any of its IDs in the next write.
    verifiedResponseToolSubmission(parent,results,submitted,{
      ...original,conversationId:before.conversation,partialAppend:true,confirmedCallIds,
      submissionTargets:{...targets,resolved_items:rows}
    });
    confirmedCallIds.push(...targets.call_ids);
    for (const row of rows) entries.push(inputRow(row,row));
  }
  return {confirmedCallIds,entries};
}

/** Local history and approvals for the original terminal reader. No I/O. */
export async function toolFollowupBindings(parent, results, submitted, options) {
  if (Object.hasOwn(options,'followupId')) throw new TypeError('Unexpected follow-up ID for initial read');
  return followup(null,parent,results,submitted,options,{bindingsOnly:true});
}

/** Read the response and its complete stored history in ascending order.
 * before is an independently saved pre-write input projection, in the same tenant.
 */
export async function readToolFollowup(client, parent, results, submitted, options) {
  return followup(client,parent,results,submitted,options);
}

/** Resume one SSE GET privately. Never advance application state on a partial read. */
export async function resumeToolFollowup(client, parent, results, submitted, options) {
  const {checkpoint,checkpointKey,checkpointScope,...rest} = options;
  return followup(client,parent,results,submitted,rest,
    {resume:{checkpoint,key:checkpointKey,scope:checkpointScope}});
}

/** Look up an unknown ID once by its original operation key. Never create. */
export async function recoverToolFollowup(client, parent, results, submitted, options) {
  const {key,capabilities,...rest} = options;
  if (Object.hasOwn(rest,'followupId')) throw new TypeError('Unexpected follow-up ID for key lookup');
  return followup(client,parent,results,submitted,rest,{recovery:{key,capabilities}});
}

async function followup(client, parent, results, submitted, options, {recovery,resume,bindingsOnly=false}={}) {
  const {request:posted,responseId,followupId:known,before,submissionTargets:proof,toolHistory,mcpDecisions,
    confirmedAppends,parentPromptVersion,parentMcpApprovalRequests,followupPromptVersion,followupPromptItems,
    beta=false,multiAgent=false,
    limit=100,maxPages=41,...extra} = snapshotToolHistory(options);
  let request = posted;
  const invalid = () => { throw new ResponseStreamProtocolError('Unverified response tool input',known); };
  const validId = id => itemId(id) && id.startsWith('resp_') && id.length > 5 &&
    id !== responseId && id !== request?.previous_response_id;
  const fixed = before && Object.hasOwn(before,'previous_response_id');
  const selector = fixed ? 'previous_response_id' : 'conversation';
  if (Object.keys(extra).length || !before || Object.keys(before).length !== 2 ||
      !Array.isArray(before.items) || !before.items.length || !itemId(before[selector]) ||
      !proof || Object.hasOwn(proof,'resolved_items') || !Array.isArray(submitted?.input) ||
      !submitted.input.length || (!recovery && !bindingsOnly && !validId(known)) ||
      parent?.id !== responseId || typeof beta !== 'boolean' || typeof multiAgent !== 'boolean' ||
      !Number.isInteger(limit) || limit < 1 || limit > 100 ||
      !Number.isInteger(maxPages) || maxPages < 1 || maxPages > 4096 ||
      !request || Object.hasOwn(request,'extra_body')) invalid();
  if (fixed) {
    if (before.previous_response_id !== responseId || submitted.previous_response_id !== responseId ||
        submitted.conversation != null || request.store === false || parent.store === false) invalid();
  } else if (submitted.previous_response_id != null ||
      [parent,request,submitted].some(source => owner(source) !== before.conversation) ||
      (typeof submitted.conversation === 'object' && Object.keys(submitted.conversation).length !== 1)) invalid();
  const body = structuredClone(submitted);
  const originals = followupPromptItems ?? [];
  if (!Array.isArray(originals) || originals.length > 512 || (originals.length && !followupPromptVersion)) invalid();
  const [template,followupDefaults] = promptPrefix(body,followupPromptVersion,invalid,
    {inherited:before,referenced_items:originals},known,multiAgent,true);
  if (Object.hasOwn(followupDefaults,'tools') && body.tools === undefined) {
    registeredTools(followupDefaults.tools,invalid,known,false,true);
  }
  const count = before.items.length + template.length + body.input.length;
  if (count > Math.min(4096,limit*maxPages)) invalid();
  parent = structuredClone(parent);
  results = structuredClone(results);
  const [prefix,defaults] = promptPrefix(request,parentPromptVersion,invalid,toolHistory,responseId,multiAgent);
  if (parentPromptVersion != null) {
    const supplied = typeof request.input === 'string' ? [{role:'user',content:request.input}] : (request.input ?? []);
    if (!Array.isArray(supplied)) invalid();
    // The original reader resolves declarations from the version. Only
    // the later, unregistered comparison copy needs the explicit prefix.
    readResponseResource(parent,{request,responseId,toolHistory,promptVersion:parentPromptVersion,
      mcpApprovalRequests:parentMcpApprovalRequests});
    if (parent.prompt?.version !== parentPromptVersion.version) invalid();
    // [] replaces all defaults. The catalog applies additions at their slots.
    if (Object.hasOwn(defaults,'tools') && request.tools === undefined) registeredTools(defaults.tools,invalid,responseId,false,true);
    for (const key of Object.keys(defaults)) if (request[key] === undefined) request[key] = defaults[key];
    request.input = [...prefix,...supplied];
    delete request.prompt;
    delete parent.prompt;
  }
  const original = {request,responseId,toolHistory,mcpApprovalRequests:parentMcpApprovalRequests};
  bindParentTargets(request,toolHistory,before.items,invalid);
  const registration = {defaults:followupDefaults,template};
  const {positions,approvals,mcpApprovalRequests} = resultPositions(parent,body,original,mcpDecisions,invalid,registration);
  const {confirmedCallIds,entries} = confirmedInputs(confirmedAppends,parent,original,before,fixed,invalid);
  let rows = [];
  if (positions.length) {
    rows = responseToolOutputs(parent,results,{...original,confirmedCallIds});
  } else {
    if (Object.hasOwn(proof,'stored_items')) invalid();
    verifyFollowupSubmission(parent,results,body,{...original,mcpDecisions,confirmedCallIds},registration);
  }
  if (!Array.isArray(proof.call_ids) || Object.keys(proof).some(k => !['call_ids','stored_items'].includes(k))) invalid();
  const targets = new Set(proof.call_ids);
  if (proof.call_ids.length !== rows.length ||
      rows.length !== positions.length || rows.some(row => !targets.has(row.call_id))) invalid();
  const itemIds = new Set();
  for (const row of before.items) {
    if (!itemId(row?.id) || itemIds.has(row.id)) invalid();
    itemIds.add(row.id);
  }
  // The parent may itself have been created from a different selector.
  const prior = toolHistory?.inherited;
  if (request.conversation != null || request.previous_response_id != null) {
    if (!Array.isArray(prior?.items)) invalid();
  } else if (prior != null || request.prompt != null || request.agent != null || request.session != null ||
      (request.input == null && (Object.hasOwn(request,'input') || request.instructions == null))) invalid();
  const inherited = prior?.items ?? [];
  const references = new Map((toolHistory?.referenced_items ?? []).map(r => [r.id,r]));
  const inputs = typeof request.input === 'string' ? [{role:'user',content:request.input}] : (request.input ?? []);
  if (!Array.isArray(inputs)) invalid();
  const current = inputs.map(row => {
    if (reference(row)) return references.get(row?.id);
    if (row?.type === 'function_call_output' && row.id != null && row.call_id == null)
      return originalResult(row,references.get(row.id),known);
    if (row?.type === 'local_shell_call_output' && !Object.hasOwn(row,'call_id') && references.has(row.id))
      return originalResult(row,references.get(row.id),known);
    return row;
  });
  const parentRows = [...inherited,...(toolHistory?.sealed_prefix?.items ?? []),...current,...parent.output];
  if (parentRows.length + entries.length !== before.items.length ||
      !isDeepStrictEqual(before.items.slice(parentRows.length),entries)) invalid();
  for (const [i,row] of parentRows.entries()) {
    const saved = before.items[i];
    if (!row || (row.id != null && row.id !== saved.id)) invalid();
    const expected = i < inherited.length ? row : inputRow(row,saved);
    if (!isDeepStrictEqual(mcpPageItem(saved,known),mcpPageItem(expected,known))) invalid();
  }

  // Resolve program children only on a GET comparison copy. Keep the
  // original operation and all saved IDs for the final page verification.
  const lookup = structuredClone(body), idsNeeded = new Set();
  const stored = Object.hasOwn(proof,'stored_items') ? proof.stored_items : [];
  if (!Array.isArray(stored) || stored.length > rows.length || stored.some(row => !itemId(row?.id))) invalid();
  const byId = new Map(stored.map(row => [row.id,row]));
  if (byId.size !== stored.length) invalid();
  for (const [i,pos] of positions.entries()) {
    const item = lookup.input[pos];
    if (reference(item)) {
      if (!itemId(item?.id)) invalid();
      idsNeeded.add(item.id);
    } else if (item.type === 'function_call_output') {
      if (item.id != null && item.call_id == null) {
        if (originalResult(item,byId.get(item.id),known).call_id !== proof.call_ids[i]) invalid();
        // Keep the original target visible during key replay and resumption.
        if (item.caller?.type === 'program') {
          idsNeeded.add(item.id);
          continue;
        }
      }
      item.call_id ??= proof.call_ids[i];
    }
  }
  if (originals.some(row => idsNeeded.has(row.id))) invalid();
  const history = {inherited:before,referenced_items:[...originals,...stored.filter(row => idsNeeded.has(row.id))]};
  const bindings = {toolHistory:history,...(mcpApprovalRequests ? {mcpApprovalRequests} : {}),
    ...(followupPromptVersion != null ? {promptVersion:followupPromptVersion} : {})};
  if (bindingsOnly) return bindings;
  const cursor = resume && ResponseStreamCursor.fromCheckpoint(resume.checkpoint,
    {key:resume.key,scope:resume.scope,responseId:known});
  const scoped = reader(client);
  const checks = {beta,multiAgent,...snapshotToolHistory(bindings,known)};
  // The replay marker must accompany the exact original operation. The
  // resolved comparison copy is only for a GET with a previously known ID.
  let reply;
  if (recovery) {
    try {
      reply = await recoverStoredResponse(scoped,body,{...checks,...recovery});
    } catch (error) {
      // A conversation write omits the application parent on the wire.
      if (error instanceof ResponsePending && !validId(error.response_id)) invalid();
      if ((error instanceof ResponseStreamError || error instanceof ResponseStreamProtocolError) &&
          error.response_id != null && !validId(error.response_id)) error.response_id = undefined;
      throw error;
    }
  } else if (cursor) {
    // The checkpoint pins the original submission, not the GET comparison copy.
    reply = await resumeStoredResponse(scoped,body,{...checks,cursor});
  } else {
    reply = await retrieveStoredResponse(scoped,lookup,{...checks,responseId:known});
  }
  const followupId = recovery ? reply.id : known;
  if (!validId(followupId) || reply.id !== followupId || reply.status !== 'completed') invalid();
  if (fixed) {
    if (reply.previous_response_id !== responseId || reply.conversation != null) invalid();
  } else if (reply.previous_response_id != null || owner(reply) !== before.conversation) invalid();
  // A valid prewarm response can omit execution. Input pages alone do
  // not confirm whether the service actually processed each decision.
  if (mcpApprovalRequests?.length) {
    const pending = new Set(mcpApprovalRequests.map(row => row.id));
    for (const row of reply.output ?? []) {
      if (row.type === 'mcp_call' && ['completed','failed'].includes(row.status)) {
        pending.delete(row.approval_request_id);
      }
    }
    if (pending.size) invalid();
  }
  // Generated template IDs are only available on the saved input pages.
  const newCalls = new Set((reply.output ?? []).filter(item =>
    ['function_call','custom_tool_call'].includes(item.type)).map(item => item.id));
  const ids=[], resolved=[];
  // Page through the entire immutable input. A latest conversation page
  // cannot identify the turn, even when its last result happens to match.
  while (ids.length < count) {
    let page;
    try {
      page = await readResponseInputPage(scoped,followupId,{processedIds:[...ids],order:'asc',limit,beta,multiAgent,exactFileSearch:true});
    } catch (error) {
      if (!(error instanceof InputPageError)) throw error;
      throw new ResponseStreamProtocolError('Unverified response tool input',followupId);
    }
    if (page.data.length !== Math.min(limit,count-ids.length)) invalid();
    for (const row of page.data) {
      if (newCalls.has(row.id)) invalid();
      if (ids.length < before.items.length) {
        if (!isDeepStrictEqual(mcpPageItem(row,followupId),mcpPageItem(before.items[ids.length],followupId))) invalid();
      } else if (ids.length < before.items.length + template.length) {
        const expected = template[ids.length-before.items.length];
        if ((expected.id != null && expected.id !== row.id) ||
            !isDeepStrictEqual(mcpPageItem(row,followupId),inputRow(expected,row))) invalid();
      } else if (approvals.has(ids.length-before.items.length-template.length)) {
        const expected = approvals.get(ids.length-before.items.length-template.length);
        if (!isDeepStrictEqual(row,{...expected,id:row.id})) invalid();
      } else {
        resolved.push(row);
      }
      ids.push(row.id);
    }
    if (page.has_more !== (ids.length < count)) invalid();
  }
  verifyFollowupSubmission(parent,results,body,{
    ...original,mcpDecisions,confirmedCallIds,
    submissionTargets:resolved.length ? {...proof,resolved_items:resolved} : undefined
  },registration);
  return reply;
}
