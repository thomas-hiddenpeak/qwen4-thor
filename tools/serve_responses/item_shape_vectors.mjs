// Compare native validation against the actual pinned SDK's TypeScript checker.
// Graph-derived candidates are not their own oracle: the SDK compiler decides
// assignability for every complete JSON literal, including negative mutations.
// A union's excess-property check can combine fields from different members.
// Require a concrete declared member too; retain both compiler observations.
import { createRequire } from 'node:module';
import { createHash } from 'node:crypto';
import { readFileSync, writeFileSync, mkdirSync, realpathSync } from 'node:fs';
import { resolve } from 'node:path';
const [sdkDir, compilerDir, graphFile, outputDir, httpFile] = process.argv.slice(2);
if (!outputDir || process.argv.length > 7)
  throw new Error('SDK_DIR COMPILER_DIR GRAPH OUTPUT_DIR [OPENAPI.json]');
const sdk = realpathSync(resolve(sdkDir, 'node_modules/openai'));
const compiler = realpathSync(resolve(compilerDir, 'node_modules/typescript'));
const read = path => readFileSync(path, 'utf8');
const hash = path => createHash('sha256').update(readFileSync(path)).digest('hex');
if (JSON.parse(read(resolve(sdk, 'package.json'))).version !== '7.47.0' ||
    JSON.parse(read(resolve(compiler, 'package.json'))).version !== '5.9.3')
  throw new Error('pinned compiler/SDK identity mismatch');
const ts = createRequire(resolve(compiler, 'package.json'))(resolve(compiler, 'lib/typescript.js'));
const graph = JSON.parse(read(graphFile));
const live = graph.profile === 'q4t-openai-live-types-v1';
const realtime = graph.profile === 'q4t-openai-realtime-types-v1';
const items = graph.profile === 'q4t-openai-item-types-v1';
let webCall;
let webStatuses;
let httpSource;
if (items) {
  const sha256 = '718389d43b97973b8687134f17e5d4c502660538cb8207bf0617288f20819057';
  if (!httpFile || hash(httpFile) !== sha256)
    throw new Error('Responses item vectors require the pinned official OpenAPI JSON');
  const schemas = JSON.parse(read(httpFile)).components.schemas;
  webCall = schemas.WebSearchToolCall;
  webStatuses = schemas.WebSearchCallStatus.enum;
  if (webCall.type !== 'object' || webCall.required.join(',') !== 'id,type,status' ||
      webCall.properties.id.type !== 'string' ||
      webCall.properties.type.enum.join(',') !== 'web_search_call' ||
      webCall.properties.status.$ref !== '#/components/schemas/WebSearchCallStatus' ||
      webCall.properties.action.type !== 'object' || !Array.isArray(webStatuses))
    throw new Error('unrecognized HTTP web search call schema');
  httpSource = {repository: 'openai/openai-openapi',
    revision: '926a7b8133226630bac025350e84b0ca5c31d45a', sha256,
    component: 'WebSearchToolCall'};
}
for (const [file, expected] of Object.entries(graph.sources_sha256))
  if (hash(resolve(sdk, file)) !== expected) throw new Error(`source drift: ${file}`);
function value(index, active = new Set()) {
  if (active.has(index)) throw new Error('recursive fixture requires explicit exemplar');
  const next = new Set(active); next.add(index);
  const node = graph.nodes[index];
  switch (node.kind) {
    case 'literal': return node.value;
    case 'null': return null;
    case 'string': return 'fixture';
    case 'number': return 1;
    case 'boolean': return false;
    case 'any': return { arbitrary: [17, null, { nested: true }] };
    case 'array': return [];
    case 'tuple': return node.elements.slice(0, node.required).map(x => value(x, next));
    case 'union': {
      for (const member of node.variants) {
        try { return value(member, next); } catch {}
      }
      throw new Error('no finite union exemplar');
    }
    case 'object': {
      const result = {};
      for (const field of node.fields)
        if (!field.optional || field.name === 'type') result[field.name] = value(field.type, next);
      if (node.additional !== null) result.dynamic_sdk_key = value(node.additional, next);
      return result;
    }
    default: throw new Error(`no exemplar for ${node.kind}`);
  }
}
const itemTypes = {
  input_item: 'ResponseInputItem',
  output_item: 'ResponseOutputItem',
  conversation_item: 'ConversationItem',
};
const shellTypes = Object.fromEntries(Object.entries({
  shell_auto: 'ContainerAuto',
  shell_reference: 'ContainerReference',
}).filter(([shape]) => Object.hasOwn(graph.roots, shape)));
const vectors = [];
for (const [shape, root] of Object.entries(graph.roots)) {
  for (const [i, member] of (graph.nodes[root].variants ?? [root]).entries()) {
    const minimal = value(member);
    // Keep the SDK's complete exemplar and its independent missing-action
    // compiler verdict even though the HTTP graph also allows omission.
    const sdkAction = items && minimal.type === 'web_search_call'
      ? graph.nodes[member].fields.find(f => f.name === 'action') : undefined;
    const input = sdkAction ? {action: value(sdkAction.type), ...minimal} : minimal;
    vectors.push({ name: `${shape}_${i}_valid`, shape, input, positive: true });
    vectors.push({ name: `${shape}_${i}_extra`, shape, input: { ...input, q4t_unknown_item_field: 1 } });
    vectors.push({ name: `${shape}_${i}_wrong_root`, shape, input: 'not-an-item' });
    for (const field of graph.nodes[member].fields ?? []) {
      if (!field.optional || field === sdkAction) {
        const without = { ...input }; delete without[field.name];
        vectors.push({ name: `${shape}_${i}_missing_${field.name}`, shape, input: without });
      }
    }
  }
}
// Independent, explicit shapes exercise optional/null/open-map boundaries.
if (!realtime && !live) vectors.push(
  { name: 'manual_pending_tool', shape: 'input_item', input: { type: 'function_call', call_id: 'call_1', name: 'lookup', arguments: '{' } },
  { name: 'manual_missing_tool_name', shape: 'input_item', input: { type: 'function_call', call_id: 'call_1', arguments: '{}' } },
  { name: 'manual_refusal', shape: 'conversation_item', input: { type: 'message', id: 'msg_1', role: 'assistant', status: 'completed', content: [{ type: 'refusal', refusal: 'No' }] } },
  { name: 'manual_image_original', shape: 'input_item', input: { type: 'message', role: 'user', content: [{ type: 'input_image', image_url: 'data:image/png;base64,AA==', detail: 'original' }] } },
  { name: 'manual_image_unknown_detail', shape: 'input_item', input: { type: 'message', role: 'user', content: [{ type: 'input_image', image_url: 'data:image/png;base64,AA==', detail: 'wrong' }] } },
  { name: 'manual_open_map', shape: 'input_item', input: { type: 'tool_search_output', call_id: 'call_1', tools: [{ type: 'function', name: 'lookup', parameters: { arbitrary: [1, { keep: true }] }, strict: false }] } },
);
if (items && shellTypes.shell_auto) {
  for (const [name, fields] of [
    ['files', {file_ids: ['file_1']}],
    ['file_type', {file_ids: [1]}],
    ['network', {network_policy: {type: 'disabled'}}],
    ['network_type', {network_policy: {type: 'unknown'}}],
  ]) {
    vectors.push({name: 'shell_auto_' + name, shape: 'shell_auto',
      input: {type: 'container_auto', ...fields}});
  }
}
if (items && shellTypes.shell_reference) {
  vectors.push({name: 'shell_reference_wrong_id', shape: 'shell_reference',
    input: {type: 'container_reference', container_id: 9}});
}
if (items) {
  for (const shape of Object.keys(itemTypes)) {
    const base = {type: 'web_search_call', id: 'ws_1', status: 'failed'};
    const search = {...base, status: 'completed', action: {type: 'search'}};
    const image = {type: 'image_result', image_url: 'https://example.com/image'};
    for (const [suffix, input] of [
      ['null_action', {...base, action: null}],
      ['unknown_action', {...base, action: {type: 'unknown_action'}}],
      ['unknown_status', {...base, status: 'unknown_status'}],
      ['missing_id', {type: base.type, status: base.status}],
      ['image_without_source_page', {...search, results: [image]}],
      ['image_fractional_width', {...search, results: [{...image,
        source_website_url: 'https://example.com/', image_width: 1.5}]}],
    ]) vectors.push({name: shape + '_web_' + suffix, shape, input});
  }
}
if (realtime) vectors.push(
  { name: 'call_accept_flat', shape: 'call_accept', input: {type:'realtime', output_modalities:['audio'], instructions:'Answer the caller'}, positive:true },
  { name: 'call_accept_live_wrapper', shape: 'call_accept', input: {session:{type:'live'}} },
  { name: 'call_reject_without_status', shape:'call_reject', input:{}, positive:true },
  { name: 'call_reject_status_null', shape:'call_reject', input:{status_code:null} },
  { name: 'call_refer_sips', shape:'call_refer', input:{target_uri:'sips:help@desk.invalid'}, positive:true },
  { name: 'manual_empty_tool_output', shape: 'conversation_item', input: { type: 'function_call_output', call_id: 'call_1', output: '' }, positive: true },
  { name: 'manual_partial_call_history', shape: 'conversation_item', input: { type: 'function_call', name: 'lookup', arguments: '{', status: 'incomplete' }, positive: true },
  { name: 'manual_user_mixed_media', shape: 'conversation_item', input: { type: 'message', role: 'user', content: [{ type: 'input_text', text: 'describe' }, { type: 'input_audio', audio: 'AA==', transcript: 'reference only' }, { type: 'input_image', image_url: 'data:image/png;base64,AA==', detail: 'high' }] }, positive: true },
  { name: 'manual_output_audio', shape: 'conversation_item', input: { type: 'message', role: 'assistant', content: [{ type: 'output_audio', audio: 'AA==', transcript: 'hello' }] }, positive: true },
  { name: 'manual_role_mismatch', shape: 'conversation_item', input: { type: 'message', role: 'system', content: [{ type: 'input_audio', audio: 'AA==' }] } },
  { name: 'manual_response_empty_context', shape: 'response_create', input: { conversation: 'none', input: [], output_modalities: ['text'], tool_choice: 'none', max_output_tokens: 'inf' }, positive: true },
  { name: 'manual_response_reference', shape: 'response_create', input: { input: [{ type: 'item_reference', id: 'item_2' }] }, positive: true },
  { name: 'manual_response_reference_missing_type', shape: 'response_create', input: { input: [{ id: 'item_1' }] } },
  { name: 'manual_update_turn_null', shape: 'client_event', input: { type: 'session.update', session: { type: 'realtime', audio: { input: { turn_detection: null } } } }, positive: true },
  { name: 'manual_argument_delta', shape: 'server_event', input: { type: 'response.function_call_arguments.delta', event_id: 'e_1', response_id: 'r_1', item_id: 'i_1', output_index: 0, call_id: 'c_1', delta: '{' }, positive: true },
);
const liveTypes = {
  client_event: ['live', 'ClientEvent'], server_event: ['live', 'ServerEvent'],
  session_start: ['live', 'SessionConfig'], session_update: ['live', 'SessionUpdateConfig'],
  session: ['live', 'SessionResource'], media_create: ['live', 'LiveCreateParams'],
  media_created: ['live', 'LiveCreateResponse'],
  sideband_client: ['sideband/sideband', 'ConnectClientEvent'],
  sideband_server: ['sideband/sideband', 'ConnectServerEvent'],
  fork_client: ['forks/forks', 'ForkClientEvent'],
  fork_server: ['forks/forks', 'ForkServerEvent'],
  session_accept: ['sessions', 'SessionAcceptParams'],
  session_fork: ['sessions', 'SessionForkParams'],
  session_forked: ['sessions', 'SessionForkResponse'],
  session_refer: ['sessions', 'SessionReferParams'],
  session_reject: ['sessions', 'SessionRejectParams'],
};
const types = live ? Object.fromEntries(Object.entries(liveTypes).map(([k,v])=>[k,v[1]])) : realtime ? {
  conversation_item: 'ConversationItem', client_event: 'RealtimeClientEvent',
  server_event: 'RealtimeServerEvent', response_create: 'RealtimeResponseCreateParamsWithReferencesParam',
  session: 'RealtimeSessionCreateRequest', response: 'RealtimeResponse',
  call_accept: 'CallAcceptParams', call_refer: 'CallReferParams', call_reject: 'CallRejectParams',
  client_secret_create: 'ClientSecretCreateParams', client_secret_created: 'ClientSecretCreateResponse',
  translation_secret_create: 'RealtimeTranslationClientSecretCreateRequest',
  translation_secret_created: 'RealtimeTranslationClientSecretCreateResponse',
  translation_session_create: 'RealtimeTranslationSessionCreateRequest',
  translation_session_update: 'RealtimeTranslationSessionUpdateRequest',
  translation_session: 'RealtimeTranslationSession',
  translation_client_event: 'RealtimeTranslationClientEvent',
  translation_server_event: 'RealtimeTranslationServerEvent',
} : {...itemTypes, ...shellTypes};
if (Object.keys(graph.roots).some(shape => !Object.hasOwn(types, shape)))
  throw new Error('The graph contains a root without an SDK type');
if (realtime) vectors.push(
  {name:'translation_credentials_with_transcription',shape:'translation_secret_create',positive:true,input:{
    session:{model:'gpt-realtime-translate',audio:{input:{noise_reduction:null,
      transcription:{model:'gpt-realtime-whisper'}},output:{language:'fr'}}}}},
  {name:'translation_create_with_conversation_type',shape:'translation_session_create',input:{
    type:'realtime',model:'gpt-realtime-translate'}},
  {name:'translation_update_clears_transcription',shape:'translation_session_update',positive:true,
    input:{audio:{input:{transcription:null}}}},
  {name:'translation_immutable_model',shape:'translation_session_update',input:{model:'other'}},
  {name:'translation_pcm_output',shape:'translation_server_event',positive:true,input:{
    type:'session.output_audio.delta',event_id:'ev',delta:'AAA=',sample_rate:24000,channels:1,format:'pcm16'}},
  {name:'translation_conversation_event',shape:'translation_client_event',input:{type:'response.create'}},
  {name:'secret_default',shape:'client_secret_create',positive:true,input:{}},
  {name:'secret_transcription',shape:'client_secret_create',positive:true,input:{
    expires_after:{anchor:'created_at',seconds:10},session:{type:'transcription',
      audio:{input:{transcription:{model:'qwen3-asr-0.6b'}}}}}},
  {name:'secret_realtime',shape:'client_secret_create',positive:true,input:{
    session:{type:'realtime',instructions:'look up the project record'}}},
  {name:'secret_unknown_anchor',shape:'client_secret_create',input:{expires_after:{anchor:'last_use'}}},
  {name:'secret_wrong_session',shape:'client_secret_create',input:{session:{type:'live'}}},
  {name:'secret_reply_has_distinct_expiries',shape:'client_secret_created',positive:true,input:{
    value:'ek_fixture',expires_at:100,session:{id:'sess_fixture',type:'realtime',object:'realtime.session',expires_at:500}}},
  {name:'secret_reply_requires_value',shape:'client_secret_created',input:{
    expires_at:100,session:{id:'sess_fixture',type:'transcription',object:'realtime.transcription_session'}}},
);
if(live) vectors.push(
 {name:'manual_start_native_model_pcm',shape:'client_event',positive:true,input:{type:'session.start',event_id:'s1',session:{model:'q4t',audio:{format:{type:'audio/pcm',rate:16000}},store:false}}},
 {name:'manual_start_model_missing',shape:'client_event',input:{type:'session.start',session:{audio:{format:{type:'audio/pcm',rate:24000}}}}},
 {name:'manual_pcm_bad_rate',shape:'session_start',input:{model:'q4t',audio:{format:{type:'audio/pcm',rate:44100}}}},
 {name:'manual_update_voice_is_not_mutable',shape:'session_update',input:{audio:{output:{voice:'alloy'}}}},
 {name:'manual_nullable_delegation_and_empty_triggers',shape:'session_update',positive:true,input:{delegation:null,triggers:[]}},
 {name:'manual_initial_history',shape:'session_start',positive:true,input:{model:'q4t',input:[{role:'user',content:[{type:'input_text',text:'hello'}]}]}},
 {name:'manual_append_has_no_realtime_alias',shape:'client_event',input:{type:'input_audio_buffer.append',audio:'AA=='}},
 {name:'manual_usage_is_duration',shape:'server_event',positive:true,input:{type:'session.usage.updated',event_id:'e1',usage:{seconds:0.25}}},
 {name:'manual_tokens_do_not_replace_duration',shape:'server_event',input:{type:'session.usage.updated',event_id:'e1',usage:{total_tokens:42}}},
 {name:'manual_closed_snapshot_remains_active',shape:'server_event',positive:true,input:{type:'session.closed',event_id:'e2',reason:'close_requested',session:{id:'live_1',expires_at:1000,model:'q4t',status:'active'},usage:{seconds:0.25}}},
 {name:'manual_closed_without_usage',shape:'server_event',input:{type:'session.closed',event_id:'e2',reason:'close_requested',session:{id:'live_1',expires_at:1000,model:'q4t',status:'active'}}},
 {name:'manual_thinking_silent_context',shape:'client_event',positive:true,input:{type:'session.thinking.append',content:'working',delegation_id:null}},
);
const directory = resolve(outputDir); mkdirSync(directory, { recursive: true });
const fixture = resolve(directory, 'sdk-shape-cases.mts');
const realtimeFile = shape => resolve(sdk, 'src/resources/realtime', shape.startsWith('call_') ? 'calls.ts' :
  shape.startsWith('client_secret_') ? 'client-secrets.ts' : 'realtime.ts');
let source = live ? Object.entries(liveTypes).map(([shape,[file,name]])=>`import type { ${name} } from ${JSON.stringify(resolve(sdk,'src/resources/live/'+file+'.ts'))};`).filter((x,i,a)=>a.indexOf(x)===i).join('\n')+'\n' : realtime ? Object.entries(types).map(([shape,name]) => `import type { ${name} } from ${JSON.stringify(realtimeFile(shape))};\n`).join('') :
  `import type { ${['ResponseInputItem', 'ResponseOutputItem', ...Object.values(shellTypes)].join(', ')} } from ${JSON.stringify(resolve(sdk, 'src/resources/responses/responses.ts'))};\n` +
  `import type { ConversationItem } from ${JSON.stringify(resolve(sdk, 'src/resources/conversations/items.ts'))};\n`;
const ranges = [];
for (const [i, item] of vectors.entries()) {
  const begin = source.length;
  source += `export const case${i}: ${types[item.shape]} = ${JSON.stringify(item.input)};\n`;
  ranges.push({ begin, end: source.length });
}
writeFileSync(fixture, source);
const program = ts.createProgram([fixture], {
  target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.NodeNext,
  moduleResolution: ts.ModuleResolutionKind.NodeNext, strict: true,
  skipLibCheck: true, noEmit: true, allowImportingTsExtensions: true, types: [],
});
const diagnostics = ts.getPreEmitDiagnostics(program).filter(x => x.file?.fileName === fixture);
if (diagnostics.some(x => x.start < ranges[0].begin)) throw new Error('SDK import could not be checked');
for (let i = 0; i < vectors.length; ++i) {
  const errors = diagnostics.filter(d => d.start >= ranges[i].begin && d.start < ranges[i].end);
  vectors[i].union_accepted = errors.length === 0;
  vectors[i].diagnostics = errors.map(d => ({ code: d.code, message: ts.flattenDiagnosticMessageText(d.messageText, '\n') }));
  if (vectors[i].positive && !vectors[i].union_accepted)
    throw new Error(`generated graph contradicts SDK: ${vectors[i].name}: ${JSON.stringify(vectors[i].diagnostics)}`);
}
const checker = program.getTypeChecker();
const memberNames = {};
for (const [shape, name] of Object.entries(types)) {
  const file = resolve(sdk, live ? 'src/resources/live/'+liveTypes[shape][0]+'.ts' : realtime ? realtimeFile(shape) : shape === 'conversation_item'
    ? 'src/resources/conversations/items.ts' : 'src/resources/responses/responses.ts');
  const module = checker.getSymbolAtLocation(program.getSourceFile(file));
  const symbol = checker.getExportsOfModule(module).find(x => x.name === name);
  const declared = checker.getDeclaredTypeOfSymbol(symbol);
  const members = declared.isUnion() ? declared.types : [declared];
  if (members.length !== (graph.nodes[graph.roots[shape]].variants ?? [graph.roots[shape]]).length)
    throw new Error(`SDK member count changed: ${shape}`);
  memberNames[shape] = members.map(member => {
    const symbol = member.aliasSymbol ?? member.symbol;
    const qualified = checker.getFullyQualifiedName(symbol);
    const match = /^"([^"]+)"\.(.+)$/.exec(qualified);
    const file = symbol.declarations[0].getSourceFile().fileName;
    if (!match || !file.startsWith(sdk + '/src/'))
      throw new Error(`cannot resolve concrete SDK type: ${qualified}`);
    return { name: match[2], type: `import(${JSON.stringify(file)}).${match[2]}` };
  });
}
const concreteFixture = resolve(directory, 'sdk-concrete-cases.mts');
let concreteSource = '';
const concreteRanges = [];
for (const [i, item] of vectors.entries()) {
  // A value rejected by the whole union cannot satisfy one of its members.
  if (!item.union_accepted) continue;
  for (const [j, member] of memberNames[item.shape].entries()) {
    const begin = concreteSource.length;
    concreteSource += `export const case${i}_${j}: ${member.type} = ${JSON.stringify(item.input)};\n`;
    concreteRanges.push({ begin, end: concreteSource.length, vector: i, name: member.name });
  }
}
writeFileSync(concreteFixture, concreteSource);
const concreteProgram = ts.createProgram([concreteFixture], program.getCompilerOptions());
const concreteDiagnostics = ts.getPreEmitDiagnostics(concreteProgram)
  .filter(x => x.file?.fileName === concreteFixture);
for (const item of vectors) item.concrete_members = [];
const rejectedMembers = new Map();
for (const range of concreteRanges) {
  const errors = concreteDiagnostics.filter(d => d.start >= range.begin && d.start < range.end);
  if (errors.length === 0) vectors[range.vector].concrete_members.push(range.name);
  else {
    if (!rejectedMembers.has(range.vector)) rejectedMembers.set(range.vector, []);
    rejectedMembers.get(range.vector).push({ member: range.name,
      diagnostics: errors.map(d => ({ code: d.code, message: ts.flattenDiagnosticMessageText(d.messageText, '\n') })) });
  }
}
for (const [i, item] of vectors.entries()) {
  item.accepted = item.concrete_members.length !== 0;
  if (item.positive && !item.accepted)
    throw new Error(`positive exemplar has no concrete SDK member: ${item.name}`);
  if (item.union_accepted && !item.accepted)
    item.concrete_rejections = rejectedMembers.get(i);
  const input = item.input;
  if (items && input?.type === 'web_search_call' && !Object.hasOwn(input, 'action')) {
    // Apart from the omitted action, require exactly the three public fields.
    // Keep the independent compiler result in accepted and record the HTTP
    // observation separately, including the malformed examples.
    item.http_accepted = Object.keys(input).length === webCall.required.length &&
      webCall.required.every(k => Object.hasOwn(input, k)) &&
      typeof input.id === 'string' && webStatuses.includes(input.status);
  }
}
const result = { profile: live ? 'q4t-sdk-live-shape-oracle-v1' : realtime ? 'q4t-sdk-realtime-shape-oracle-v1' : 'q4t-sdk-item-shape-oracle-v1', sdk_version: '7.47.0',
  compiler_version: '5.9.3', validation_mode: 'concrete-sdk-union-members',
  ...(items ? {http_source: httpSource} : {}),
  graph_sha256: hash(graphFile), fixture_sha256: hash(fixture),
  concrete_fixture_sha256: hash(concreteFixture), member_names: memberNames,
  concrete_checks: concreteRanges.length, vectors };
writeFileSync(resolve(directory, 'vectors.json'), JSON.stringify(result, null, 2) + '\n');
console.log(JSON.stringify({ total: vectors.length, accepted: vectors.filter(x => x.accepted).length,
  rejected: vectors.filter(x => !x.accepted).length,
  union_only: vectors.filter(x => x.union_accepted && !x.accepted).length,
  concrete_checks: concreteRanges.length, output: resolve(directory, 'vectors.json') }));
