// Development-only extractor. Runtime consumes the generated native type graph;
// it does not load Node, TypeScript, the SDK, or a network schema service.
import { addFieldBounds, addTemplateBounds } from './environment_bounds.mjs';
import { createHash } from 'node:crypto';
import { createRequire } from 'node:module';
import { readFileSync, realpathSync, writeFileSync } from 'node:fs';
import { resolve, relative } from 'node:path';

const [sdkDirectory, compilerDirectory, output, mode] = process.argv.slice(2);
if (!sdkDirectory || !compilerDirectory || !output ||
    (mode !== undefined && !['--api', '--realtime', '--live', '--decisions', '--multi-agent', '--agents', '--evals', '--chatkit', '--webhooks', '--automations', '--assistants', '--containers', '--skills', '--agent-sessions', '--vault-credentials', '--environments'].includes(mode)) ||
    process.argv.length > 6)
  throw new Error('usage: node generate_item_types.mjs SDK_DIR TYPESCRIPT_DIR OUTPUT [--api|--realtime|--live|--decisions|--multi-agent|--agents|--evals|--chatkit|--webhooks|--automations|--assistants|--containers|--skills|--agent-sessions|--vault-credentials|--environments]');
const sdk = realpathSync(resolve(sdkDirectory, 'node_modules/openai'));
const compiler = realpathSync(resolve(compilerDirectory, 'node_modules/typescript'));
const read = file => readFileSync(file, 'utf8');
const hash = file => createHash('sha256').update(readFileSync(file)).digest('hex');
if (JSON.parse(read(resolve(sdk, 'package.json'))).version !== '7.47.0')
  throw new Error('SDK version drift');
if (JSON.parse(read(resolve(compiler, 'package.json'))).version !== '5.9.3')
  throw new Error('TypeScript version drift');
const require = createRequire(resolve(compiler, 'package.json'));
const ts = require(resolve(compiler, 'lib/typescript.js'));
const source = resolve(sdk, 'src/resources/responses/responses.ts');
const conversation = resolve(sdk, 'src/resources/conversations/items.ts');
const conversations = resolve(sdk, 'src/resources/conversations/conversations.ts');
const inputItems = resolve(sdk, 'src/resources/responses/input-items.ts');
const inputTokens = resolve(sdk, 'src/resources/responses/input-tokens.ts');
const realtime = resolve(sdk, 'src/resources/realtime/realtime.ts');
const realtimeCalls = resolve(sdk, 'src/resources/realtime/calls.ts');
const realtimeSecrets = resolve(sdk, 'src/resources/realtime/client-secrets.ts');
const live = resolve(sdk, 'src/resources/live/live.ts');
const decisions = resolve(sdk, 'src/resources/decisions.ts');
const threads = resolve(sdk, 'src/resources/beta/threads/threads.ts');
const messages = resolve(sdk, 'src/resources/beta/threads/messages.ts');
const runs = resolve(sdk, 'src/resources/beta/threads/runs/runs.ts');
const steps = resolve(sdk, 'src/resources/beta/threads/runs/steps.ts');
const assistants = resolve(sdk, 'src/resources/beta/assistants.ts');
const skills = resolve(sdk, 'src/resources/skills/skills.ts');
const skillVersions = resolve(sdk, 'src/resources/skills/versions/versions.ts');
const containers = resolve(sdk, 'src/resources/containers/containers.ts');
const containerFiles = resolve(sdk, 'src/resources/containers/files/files.ts');
const agents = resolve(sdk, 'src/resources/beta/agents/agents.ts');
const evals = resolve(sdk, 'src/resources/evals/evals.ts');
const evalRuns = resolve(sdk, 'src/resources/evals/runs/runs.ts');
const evalItems = resolve(sdk, 'src/resources/evals/runs/output-items.ts');
const chatkitSessions = resolve(sdk, 'src/resources/beta/chatkit/sessions.ts');
const chatkitThreads = resolve(sdk, 'src/resources/beta/chatkit/threads.ts');
const webhooks = resolve(sdk, 'src/resources/webhooks/webhooks.ts');
const automations = resolve(sdk, 'src/resources/beta/agents/automations/automations.ts');
const invocations = resolve(sdk, 'src/resources/beta/agents/automations/invocations.ts');
const credentials = resolve(sdk, 'src/resources/beta/agents/vaults/credentials.ts');
const environments = resolve(sdk, 'src/resources/beta/agents/environments/environments.ts');
const environmentFiles = resolve(sdk, 'src/resources/beta/agents/environments/files.ts');
const templates = resolve(sdk, 'src/resources/beta/agents/environments/templates.ts');
const agentSessions = resolve(sdk, 'src/resources/beta/agents/sessions/sessions.ts');
const artifacts = resolve(sdk, 'src/resources/beta/agents/sessions/artifacts.ts');
const subagents = resolve(sdk, 'src/resources/beta/agents/sessions/subagents/subagents.ts');
const agentTurns = resolve(sdk, 'src/resources/beta/agents/sessions/turns/turns.ts');
const beta = resolve(sdk, 'src/resources/beta/responses/responses.ts');
const liveSessions = resolve(sdk, 'src/resources/live/sessions.ts');
const liveSideband = resolve(sdk, 'src/resources/live/sideband/sideband.ts');
const liveForks = resolve(sdk, 'src/resources/live/forks/forks.ts');
const program = ts.createProgram([source, conversation,
  ...(mode === '--api' ? [conversations, inputItems, inputTokens] : []),
  ...(mode === '--realtime' ? [realtime, realtimeCalls, realtimeSecrets] : []),
  ...(mode === '--decisions' ? [decisions] : []),
  ...(mode === '--multi-agent' ? [beta] : []),
  ...(mode === '--evals' ? [evals, evalRuns, evalItems] : []),
  ...(mode === '--chatkit' ? [chatkitSessions, chatkitThreads] : []),
  ...(mode === '--webhooks' ? [webhooks] : []),
  ...(mode === '--automations' ? [automations, invocations] : []),
  ...(mode === '--agents' ? [agents] : []),
  ...(mode === '--assistants' ? [assistants, threads, messages, runs, steps] : []),
  ...(mode === '--containers' ? [containers, containerFiles] : []),
  ...(mode === '--skills' ? [skills, skillVersions] : []),
  ...(mode === '--vault-credentials' ? [credentials] : []),
  ...(mode === '--environments' ? [environments, environmentFiles, templates] : []),
  ...(mode === '--agent-sessions' ? [agents, agentSessions, agentTurns, artifacts, subagents] : []),
  ...(mode === '--live' ? [live, liveSessions, liveSideband, liveForks] : [])], {
  target: ts.ScriptTarget.ES2022,
  module: ts.ModuleKind.NodeNext,
  moduleResolution: ts.ModuleResolutionKind.NodeNext,
  strictNullChecks: true,
  skipLibCheck: true,
  noEmit: true,
  types: [],
});
const checker = program.getTypeChecker();
const ids = new Map(), nodes = [], sources = new Set();
function track(symbol) {
  for (const declaration of symbol?.declarations ?? []) {
    const path = realpathSync(declaration.getSourceFile().fileName);
    if (path.startsWith(sdk + '/')) sources.add(path);
  }
}
function encode(type) {
  if (ids.has(type)) return ids.get(type);
  if (nodes.length >= 4096) throw new Error('type graph limit');
  const id = nodes.length;
  ids.set(type, id);
  nodes.push(null);
  track(type.aliasSymbol);
  track(type.symbol);
  const flags = type.flags;
  const F = ts.TypeFlags;
  let node;
  if (flags & (F.Any | F.Unknown)) {
    if (type.intrinsicName === 'error')
      throw new Error(`unresolved SDK type: ${checker.typeToString(type)}`);
    node = { kind: 'any' };
  } else if (flags & F.Never) {
    node = { kind: 'never' };
  } else if (flags & F.Null) {
    node = { kind: 'null' };
  } else if (flags & F.StringLiteral) {
    node = { kind: 'literal', value: type.value };
  } else if (flags & F.NumberLiteral) {
    node = { kind: 'literal', value: type.value };
  } else if (flags & F.BooleanLiteral) {
    node = { kind: 'literal', value: type.intrinsicName === 'true' };
  } else if (flags & F.String) {
    node = { kind: 'string' };
  } else if (flags & F.Number) {
    node = { kind: 'number' };
  } else if (flags & F.Boolean) {
    node = { kind: 'boolean' };
  } else if (flags & F.Undefined) {
    node = { kind: 'never' }; // JSON has no undefined value; optional is separate.
  } else if (type.isIntersection() && type.types.some(x => x.flags & F.String) &&
    type.types.every(x => (x.flags & F.String) ||
      ((x.flags & F.Object) && !checker.getPropertiesOfType(x).length &&
       !checker.getIndexTypeOfType(x, ts.IndexKind.String) &&
       !checker.getSignaturesOfType(x, ts.SignatureKind.Call).length))) {
    // SDK open string enums use string & {}. Do not traverse String.prototype
    // methods as JSON properties, or erase genuine object brand constraints.
    node = { kind: 'string' };
  } else if (type.isUnion()) {
    node = { kind: 'union', variants: type.types.filter(x => !(x.flags & F.Undefined)).map(encode) };
  } else if (checker.isTupleType(type)) {
    const elements = checker.getTypeArguments(type);
    const flags = type.target.elementFlags;
    if (flags.some(x => x & (ts.ElementFlags.Rest | ts.ElementFlags.Variadic)))
      throw new Error('variadic tuple requires explicit implementation');
    node = { kind: 'tuple', elements: elements.map(encode),
      required: flags.filter(x => x & ts.ElementFlags.Required).length };
  } else if (checker.isArrayType(type)) {
    const [element] = checker.getTypeArguments(type);
    if (!element) throw new Error('array element unresolved');
    node = { kind: 'array', element: encode(element) };
  } else if ((flags & F.Object) || type.isIntersection()) {
    const fields = [];
    for (const property of checker.getPropertiesOfType(type).sort((a, b) => a.name < b.name ? -1 : a.name > b.name ? 1 : 0)) {
      track(property);
      const declaration = property.valueDeclaration ?? property.declarations?.[0];
      // TypeScript synthesizes properties for mapped unions without a declaration.
      const propType = declaration ? checker.getTypeOfSymbolAtLocation(property, declaration) :
        checker.getTypeOfPropertyOfType(type, property.name);
      if (!propType) throw new Error(`unresolved property ${property.name}`);
      fields.push({ name: property.name,
        optional: Boolean(property.flags & ts.SymbolFlags.Optional),
        type: encode(propType) });
    }
    const index = checker.getIndexTypeOfType(type, ts.IndexKind.String);
    if (checker.getSignaturesOfType(type, ts.SignatureKind.Call).length)
      throw new Error(`callable type is not JSON data: ${checker.typeToString(type)}`);
    node = { kind: 'object', fields, additional: index ? encode(index) : null };
  } else {
    throw new Error(`unhandled type ${flags}: ${checker.typeToString(type)}`);
  }
  nodes[id] = node;
  return id;
}
function exported(file, name) {
  let symbol = checker.getSymbolAtLocation(program.getSourceFile(file));
  for (const part of name.split('.')) {
    symbol = checker.getExportsOfModule(symbol).find(x => x.name === part);
    if (!symbol) throw new Error(`missing export ${name}`);
    track(symbol);
  }
  return encode(checker.getDeclaredTypeOfSymbol(symbol));
}
const roots = mode === '--environments' ? {
  template_create: exported(templates, 'TemplateCreateParams'),
  template_update: exported(templates, 'TemplateUpdateParams'),
  template_resource: exported(templates, 'EnvironmentTemplate'),
  template_deleted: exported(templates, 'EnvironmentTemplateDeleted'),
  template_query: exported(templates, 'TemplateListParams'),
  environment_create: exported(environments, 'EnvironmentCreateParams'),
  environment_resource: exported(environments, 'EnvironmentInfo'),
  environment_query: exported(environments, 'EnvironmentListParams'),
  file_create: exported(environmentFiles, 'FileCreateParams'),
  file_resource: exported(environmentFiles, 'EnvironmentFile'),
  file_query: exported(environmentFiles, 'FileListParams'),
} : mode === '--vault-credentials' ? {
  create: exported(credentials, 'CredentialCreateParams'),
  auth_create: exported(credentials, 'CredentialAuthCreateParam'),
  auth_rotate: exported(credentials, 'CredentialAuthRotateParam'),
  resource: exported(credentials, 'Credential'),
  deleted: exported(credentials, 'CredentialDeleted'),
} : mode === '--agent-sessions' ? {
  create: exported(agentSessions, 'SessionCreateParamsBase'),
  update: exported(agentSessions, 'SessionUpdateParams'),
  resource: exported(agents, 'AgentSession'),
  deleted: exported(agents, 'AgentSessionDeleted'),
  query: exported(agentSessions, 'SessionListParams'),
  input_event: exported(agents, 'AgentSessionInputParam'),
  event: exported(agents, 'AgentSessionEvent'),
  item: exported(agents, 'AgentSessionItem'),
  turn: exported(agentTurns, 'Turn'),
  artifact: exported(artifacts, 'SessionArtifact'),
  artifact_deleted: exported(artifacts, 'SessionArtifactDeleted'),
  artifact_query: exported(artifacts, 'ArtifactListParams'),
  subagent: exported(agents, 'Subagent'),
  subagent_query: exported(subagents, 'SubagentListParams'),
} : mode === '--skills' ? {
  resource: exported(skills,'Skill'),
  list: exported(skills,'SkillList'),
  query: exported(skills,'SkillListParams'),
  update: exported(skills,'SkillUpdateParams'),
  deleted: exported(skills,'DeletedSkill'),
  version_resource: exported(skillVersions,'SkillVersion'),
  version_list: exported(skillVersions,'SkillVersionList'),
  version_query: exported(skillVersions,'VersionListParams'),
  version_deleted: exported(skillVersions,'DeletedSkillVersion'),
} : mode === '--containers' ? {
  create: exported(containers, 'ContainerCreateParams'),
  created: exported(containers, 'ContainerCreateResponse'),
  resource: exported(containers, 'ContainerRetrieveResponse'),
  list_item: exported(containers, 'ContainerListResponse'),
  query: exported(containers, 'ContainerListParams'),
  file_created: exported(containerFiles, 'FileCreateResponse'),
  file_resource: exported(containerFiles, 'FileRetrieveResponse'),
  file_list_item: exported(containerFiles, 'FileListResponse'),
  file_query: exported(containerFiles, 'FileListParams'),
} : mode === '--assistants' ? {
  create: exported(assistants, 'AssistantCreateParams'),
  update: exported(assistants, 'AssistantUpdateParams'),
  resource: exported(assistants, 'Assistant'),
  deleted: exported(assistants, 'AssistantDeleted'),
  query: exported(assistants, 'AssistantListParams'),
  thread_create: exported(threads, 'ThreadCreateParams'),
  thread_update: exported(threads, 'ThreadUpdateParams'),
  thread_resource: exported(threads, 'Thread'),
  thread_deleted: exported(threads, 'ThreadDeleted'),
  message_create: exported(messages, 'MessageCreateParams'),
  message_update: exported(messages, 'MessageUpdateParams'),
  message_resource: exported(messages, 'Message'),
  message_deleted: exported(messages, 'MessageDeleted'),
  message_query: exported(messages, 'MessageListParams'),
  run_create: exported(runs, 'RunCreateParamsBase'),
  thread_run_create: exported(threads, 'ThreadCreateAndRunParamsBase'),
  run_submit: exported(runs, 'RunSubmitToolOutputsParamsBase'),
  run_update: exported(runs, 'RunUpdateParams'),
  run_list_query: exported(runs, 'RunListParams'),
  run_resource: exported(runs, 'Run'),
  step_resource: exported(steps, 'RunStep'),
  step_list_query: exported(steps, 'StepListParams'),
  step_query: exported(steps, 'StepRetrieveParams'),
  run_event: exported(assistants, 'AssistantStreamEvent'),
} : mode === '--evals' ? {
  create: exported(evals, 'EvalCreateParams'),
  update: exported(evals, 'EvalUpdateParams'),
  eval: exported(evals, 'EvalRetrieveResponse'),
  deleted: exported(evals, 'EvalDeleteResponse'),
  query: exported(evals, 'EvalListParams'),
  run_create: exported(evalRuns, 'RunCreateParams'),
  run: exported(evalRuns, 'RunRetrieveResponse'),
  run_deleted: exported(evalRuns, 'RunDeleteResponse'),
  run_query: exported(evalRuns, 'RunListParams'),
  output_item: exported(evalItems, 'OutputItemRetrieveResponse'),
  output_query: exported(evalItems, 'OutputItemListParams'),
} : mode === '--chatkit' ? {
  create: exported(chatkitSessions, 'SessionCreateParams'),
  session: exported(chatkitThreads, 'ChatSession'),
  thread: exported(chatkitThreads, 'ChatKitThread'),
  deleted: exported(chatkitThreads, 'ThreadDeleteResponse'),
  thread_query: exported(chatkitThreads, 'ThreadListParams'),
  item_query: exported(chatkitThreads, 'ThreadListItemsParams'),
  items: exported(chatkitThreads, 'ChatKitThreadItemList'),
} : mode === '--webhooks' ? {
  create: exported(webhooks, 'WebhookCreateParams'),
  update: exported(webhooks, 'WebhookUpdateParams'),
  rotate: exported(webhooks, 'WebhookRotateSecretParams'),
  test: exported(webhooks, 'WebhookTestParams'),
  query: exported(webhooks, 'WebhookListParams'),
  endpoint: exported(webhooks, 'WebhookEndpoint'),
  with_secret: exported(webhooks, 'WebhookEndpointWithSecret'),
  deleted: exported(webhooks, 'DeletedWebhookEndpoint'),
  endpoint_list: exported(webhooks, 'WebhookEndpointList'),
  event_types: exported(webhooks, 'WebhookEventTypeList'),
  test_result: exported(webhooks, 'WebhookEndpointTestResult'),
  event: exported(webhooks, 'UnwrapWebhookEvent'),
} : mode === '--automations' ? {
  create: exported(automations, 'AutomationCreateParams'),
  update: exported(automations, 'AutomationUpdateParams'),
  resource: exported(automations, 'Automation'),
  deleted: exported(automations, 'AutomationDeleted'),
  query: exported(automations, 'AutomationListParams'),
  invocation: exported(invocations, 'AutomationInvocation'),
  invocation_query: exported(invocations, 'InvocationListParams'),
} : mode === '--agents' ? {
  create: exported(agents, 'AgentCreateParams'),
  update: exported(agents, 'AgentUpdateParams'),
  resource: exported(agents, 'Agent'),
  deleted: exported(agents, 'AgentDeleted'),
} : mode === '--multi-agent' ? {
  configuration: exported(beta, 'ResponseCreateParams.MultiAgent'),
  input_call: exported(beta, 'BetaResponseInputItem.MultiAgentCall'),
  input_result: exported(beta, 'BetaResponseInputItem.MultiAgentCallOutput'),
  output_call: exported(beta, 'BetaResponseOutputItem.MultiAgentCall'),
  output_result: exported(beta, 'BetaResponseOutputItem.MultiAgentCallOutput'),
  output_message: exported(beta, 'BetaResponseOutputMessage'),
} : mode === '--decisions' ? {
  request: exported(decisions, 'DecisionCreateParams'),
  decision: exported(decisions, 'Decision'),
} : mode === '--live' ? {
  client_event: exported(live, 'ClientEvent'),
  server_event: exported(live, 'ServerEvent'),
  session_start: exported(live, 'SessionConfig'),
  session_update: exported(live, 'SessionUpdateConfig'),
  session: exported(live, 'SessionResource'),
  media_create: exported(live, 'LiveCreateParams'),
  media_created: exported(live, 'LiveCreateResponse'),
  sideband_client: exported(liveSideband, 'ConnectClientEvent'),
  sideband_server: exported(liveSideband, 'ConnectServerEvent'),
  fork_client: exported(liveForks, 'ForkClientEvent'),
  fork_server: exported(liveForks, 'ForkServerEvent'),
  session_accept: exported(liveSessions, 'SessionAcceptParams'),
  session_fork: exported(liveSessions, 'SessionForkParams'),
  session_forked: exported(liveSessions, 'SessionForkResponse'),
  session_refer: exported(liveSessions, 'SessionReferParams'),
  session_reject: exported(liveSessions, 'SessionRejectParams'),
} : mode === '--realtime' ? {
  conversation_item: exported(realtime, 'ConversationItem'),
  client_event: exported(realtime, 'RealtimeClientEvent'),
  server_event: exported(realtime, 'RealtimeServerEvent'),
  response_create: exported(realtime,
    'RealtimeResponseCreateParamsWithReferencesParam'),
  session: exported(realtime, 'RealtimeSessionCreateRequest'),
  response: exported(realtime, 'RealtimeResponse'),
  call_accept: exported(realtimeCalls, 'CallAcceptParams'),
  call_refer: exported(realtimeCalls, 'CallReferParams'),
  call_reject: exported(realtimeCalls, 'CallRejectParams'),
  client_secret_create: exported(realtimeSecrets, 'ClientSecretCreateParams'),
  client_secret_created: exported(realtimeSecrets, 'ClientSecretCreateResponse'),
  translation_secret_create: exported(realtime, 'RealtimeTranslationClientSecretCreateRequest'),
  translation_secret_created: exported(realtime, 'RealtimeTranslationClientSecretCreateResponse'),
  translation_session_create: exported(realtime, 'RealtimeTranslationSessionCreateRequest'),
  translation_session_update: exported(realtime, 'RealtimeTranslationSessionUpdateRequest'),
  translation_session: exported(realtime, 'RealtimeTranslationSession'),
  translation_client_event: exported(realtime, 'RealtimeTranslationClientEvent'),
  translation_server_event: exported(realtime, 'RealtimeTranslationServerEvent'),
} : {
  input_item: exported(source, 'ResponseInputItem'),
  output_item: exported(source, 'ResponseOutputItem'),
  conversation_item: exported(conversation, 'ConversationItem'),
  shell_auto: exported(source, 'ContainerAuto'),
  shell_reference: exported(source, 'ContainerReference'),
};
if (mode === '--api') Object.assign(roots, {
  response_create: exported(source, 'ResponseCreateParamsBase'),
  response: exported(source, 'Response'),
  response_event: exported(source, 'ResponseStreamEvent'),
  response_retrieve: exported(source, 'ResponseRetrieveParamsBase'),
  input_items_list: exported(inputItems, 'ResponseItemList'),
  input_items_query: exported(inputItems, 'InputItemListParams'),
  conversation: exported(conversations, 'Conversation'),
  conversation_create: exported(conversations, 'ConversationCreateParams'),
  conversation_update: exported(conversations, 'ConversationUpdateParams'),
  conversation_deleted: exported(conversations, 'ConversationDeletedResource'),
  conversation_items: exported(conversation, 'ConversationItemList'),
  conversation_items_create: exported(conversation, 'ItemCreateParams'),
  conversation_items_query: exported(conversation, 'ItemListParams'),
  response_compact: exported(source, 'ResponseCompactParams'),
  compacted_response: exported(source, 'CompactedResponse'),
  input_tokens_request: exported(inputTokens, 'InputTokenCountParams'),
  input_tokens_response: exported(inputTokens, 'InputTokenCountResponse'),
});
if (mode === '--assistants') {
  // TypeScript numbers and strings do not encode the HTTP request bounds.
  const bounds = { name: {maxLength:256}, description: {maxLength:512},
    instructions: {maxLength:256000}, tools: {maxItems:128},
    temperature: {minimum:0, maximum:2}, top_p: {minimum:0, maximum:1},
    metadata: {maxProperties:16, propertyNames:{maxLength:64},
               additionalProperties:{maxLength:512}} };
  // The scoped SDK graph is for this resource family only. Array restrictions
  // belong to the field, never to a shared primitive or arbitrary tool schema.
  function codeFileLimit(index) {
    const node = nodes[index];
    if (node.kind === 'union') {
      for (const variant of node.variants) codeFileLimit(variant);
    }
    const files = node.fields?.find(field => field.name === 'file_ids');
    if (files) files.bounds = {maxItems:20};
  }
  for (const node of nodes) {
    for (const field of node.fields ?? []) {
      if (field.name === 'vector_stores' || field.name === 'vector_store_ids')
        field.bounds = {maxItems:1};
      if (field.name === 'code_interpreter') codeFileLimit(field.type);
    }
  }
  // MessageUpdateParams includes the parent path parameter on SDK calls.
  const update = nodes[roots.message_update];
  update.fields = update.fields.filter(field => field.name !== 'thread_id');
  // The SDK combines URL, query and body fields in some method signatures.
  for (const [root, excluded] of [
    ['run_create', ['include']], ['run_submit', ['thread_id']],
    ['run_update', ['thread_id']], ['step_list_query', ['thread_id']],
    ['step_query', ['thread_id', 'run_id']]]) {
    const node = nodes[roots[root]];
    node.fields = node.fields.filter(field => !excluded.includes(field.name));
  }
  for (const name of ['run_create', 'thread_run_create']) {
    for (const field of nodes[roots[name]].fields) {
      if (['max_prompt_tokens','max_completion_tokens'].includes(field.name))
        field.bounds = {type:['integer','null'], minimum:256};
      if (field.name === 'tools')
        field.bounds = {maxItems:20};
      if (['temperature','top_p'].includes(field.name)) field.bounds = bounds[field.name];
    }
  }
  function requireAttachment(index) {
    const node = nodes[index];
    if (node.kind === 'union') node.variants.forEach(requireAttachment);
    if (node.kind === 'array') {
      for (const field of nodes[node.element].fields) {
        if (field.name === 'file_id' || field.name === 'tools') field.optional = false;
      }
    }
  }
  for (const node of nodes.slice(roots.thread_create)) {
    const fields = node.fields ?? [];
    if (['role','attachments','content'].every(name => fields.some(field => field.name === name)) &&
        !fields.some(field => field.name === 'id')) {
      fields.find(field => field.name === 'content').bounds = {minItems:1};
      requireAttachment(fields.find(field => field.name === 'attachments').type);
    }
    const metadata = fields.find(field => field.name === 'metadata');
    if (metadata) metadata.bounds = bounds.metadata;
  }
  for (const root of [roots.create, roots.update, roots.resource]) {
    for (const field of nodes[root].fields) {
      if (Object.hasOwn(bounds, field.name)) field.bounds = bounds[field.name];
    }
  }
}
// Agent session HTTP options introduced after the pinned SDK.
if (mode === '--agent-sessions') {
  const append = node => nodes.push(node) - 1;
  const primitive = kind => {
    const index = nodes.findIndex(node => node.kind === kind);
    if (index < 0) throw new Error('Missing session primitive ' + kind);
    return index;
  };
  const nullable = type => append({kind: 'union', variants: [type, primitive('null')]});
  const field = (name, type, optional = true) => ({name, optional, type});
  const record = fields => append({kind: 'object', fields, additional: null});
  const ttl = append({kind: 'union', variants: ['30m', '12h'].map(
    value => append({kind: 'literal', value}))});
  const request = nullable(record([{...field('ttl', ttl), bounds: {default: '30m'}}]));
  const resource = nullable(record([field('ttl', ttl, false)]));
  const stream = record([{...field('include_obfuscation', primitive('boolean')),
                          bounds: {default: true}}]);
  for (const root of ['create', 'update', 'resource']) {
    const fields = nodes[roots[root]].fields;
    if (fields.some(f => ['prompt_cache_options', 'stream_options'].includes(f.name)))
      throw new Error('Review pinned SDK session controls');
    fields.push(field('prompt_cache_options', root === 'resource' ? resource : request));
    if (root === 'create') fields.push(field('stream_options', stream));
  }
}
// The SDK takes eval_id in the options object and places it in the URL.
if (mode === '--evals') {
  const query = nodes[roots.output_query];
  query.fields = query.fields.filter(field => field.name !== 'eval_id');
  // The frozen HTTP success schema explicitly admits null in these outputs.
  // 7.47.0 declares them non-null in TypeScript. Only widen the response
  // field edge, never its shared primitive/object or any request field.
  const nullIndex = nodes.findIndex(node => node.kind === 'null');
  if (nullIndex < 0) throw new Error('Missing null type');
  function nullableField(record, name, expected) {
    const field = nodes[record].fields.find(field => field.name === name);
    if (!field || nodes[field.type].kind !== expected)
      throw new Error('Review Eval HTTP nullability for '+name);
    const type = field.type;
    field.type = nodes.length;
    nodes.push({kind: 'union', variants: [type, nullIndex]});
  }
  for (const [name, kind] of [['model','string'], ['name','string'], ['error','object'],
      ['per_model_usage','array'], ['per_testing_criteria_results','array']])
    nullableField(roots.run, name, kind);
  const sample = nodes[roots.output_item].fields.find(field => field.name === 'sample');
  nullableField(sample.type, 'error', 'object');

}
// The frozen HTTP definition supplies value limits absent from TypeScript.
if (mode === '--chatkit') {
  function field(root, path) {
    function locate(index, [name, ...rest]) {
      const node = nodes[index];
      if (node.kind === 'union')
        return node.variants.flatMap(variant => locate(variant, [name, ...rest]));
      const entry = node.fields?.find(item => item.name === name);
      if (!entry) return [];
      return rest.length ? locate(entry.type, rest) : [entry];
    }
    const selected = [...new Set(locate(roots[root], path.split('.')))];
    if (selected.length !== 1)
      throw new Error('Expected one ChatKit HTTP field '+root+'.'+path);
    return selected[0];
  }
  const positive = {type:['integer'], minimum:1};
  field('create', 'expires_after.seconds').bounds = {...positive, maximum:600};
  field('create', 'rate_limits.max_requests_per_1_minute').bounds = positive;
  field('create', 'chatkit_configuration.file_upload.max_files').bounds = positive;
  field('create', 'chatkit_configuration.file_upload.max_file_size').bounds = {...positive, maximum:512};
  field('create', 'chatkit_configuration.history.recent_threads').bounds = positive;
  field('create', 'user').bounds = {minLength:1};
  field('create', 'workflow.state_variables').bounds = {
    maxProperties:64, propertyNames:{maxLength:64}, additionalProperties:{maxLength:10485760}
  };
  field('thread_query', 'user').bounds = {minLength:1, maxLength:512};
  for (const root of ['thread_query', 'item_query'])
    field(root, 'limit').bounds = {type:['integer'], minimum:0, maximum:100};
}
// The HTTP MCP approval resource also requires request_id. The pinned SDK
// names the same approval target approval_request_id on writes.
if (mode === undefined) {
  for (const node of nodes) {
    const type = node.fields?.find(field => field.name === 'type');
    if (!type || nodes[type.type].value !== 'mcp_approval_response') continue;
    const target = node.fields.find(field => field.name === 'approval_request_id');
    if (!target || node.fields.some(field => field.name === 'request_id'))
      throw new Error('Review MCP approval response identifiers');
    node.fields.push({ name: 'request_id', optional: true, type: target.type });
  }
}
// The HTTP shell output can carry the model call ID separately from the item
// ID. The frozen SDK sends the result ID alone. Keep its raw API graph intact.
if (mode === undefined || mode === '--live') {
  for (const node of nodes) {
    const type = node.fields?.find(field => field.name === 'type');
    if (!type || nodes[type.type].value !== 'local_shell_call_output') continue;
    const id = node.fields.find(field => field.name === 'id');
    if (!id || node.fields.some(field => field.name === 'call_id'))
      throw new Error('Review local shell output identifiers');
    node.fields.push({ name: 'call_id', optional: true, type: id.type });
  }
}
// openai-openapi 926a7b8 adds outbound SIP to the HTTP create operation.
// The pinned SDK still declares WebRTC alone. Fork has its own transport.
if (mode === '--live') {
  const add = node => nodes.push(node) - 1;
  const field = (name, type, bounds) => ({name, optional: false, type,
    ...(bounds ? {bounds} : {})});
  const object = fields => add({kind: 'object', fields, additional: null});
  const literal = value => add({kind: 'literal', value});
  const string = nodes.findIndex(node => node.kind === 'string');
  if (string < 0) throw new Error('Missing Live string type');
  const sip = field('type', literal('sip'));
  const phone = {pattern: '^\\+[1-9][0-9]{1,14}$'};
  const auth = object([field('type', literal('digest')),
    field('username', string, {minLength: 1}),
    field('password', string, {minLength: 1, writeOnly: true})]);
  const trunk = object([field('provider_url', string), field('auth', auth),
    field('caller_number', string, phone)]);
  for (const [root, alternative] of [
    ['media_create', object([sip, field('destination', string, phone),
      field('trunk', trunk)])], ['media_created', object([sip])],
  ]) {
    const transport = nodes[roots[root]].fields.find(f => f.name === 'transport');
    if (!transport) throw new Error('Missing Live HTTP transport on ' + root);
    transport.type = add({kind: 'union', variants: [transport.type, alternative]});
  }
}
if (mode === '--environments') addTemplateBounds(nodes, roots);
if (mode === undefined) {
  // The Responses HTTP reference specifies lengths separately from SDK types.
  addFieldBounds(nodes, roots.shell_auto, {
    file_ids: {maxItems: 50}, skills: {maxItems: 200},
    'skills.skill_id': {minLength: 1, maxLength: 64},
    'skills.source.data': {minLength: 1, maxLength: 70254592},
    'network_policy.allowed_domains': {minItems: 1},
    'network_policy.domain_secrets': {minItems: 1},
    'network_policy.domain_secrets.domain': {minLength: 1},
    'network_policy.domain_secrets.name': {minLength: 1},
    'network_policy.domain_secrets.value': {minLength: 1, maxLength: 10485760},
  });
  // The HTTP WebSearchToolCall requires id, type and status. A historical
  // observation can omit its action. When supplied, the SDK action union
  // still validates each search, open_page or find_in_page variant.
  const webCalls = nodes.filter(node => node.fields?.some(field =>
    field.name === 'type' && nodes[field.type].value === 'web_search_call'));
  const action = webCalls[0]?.fields.find(field => field.name === 'action');
  if (webCalls.length !== 1 || !action)
    throw new Error('Expected the pinned web search call action');
  action.optional = true;
  // The public web-search guide defines image results on the call. The
  // pinned SDK declares the include selector before it declares this field.
  const add = node => nodes.push(node) - 1;
  const string = nodes.findIndex(node => node.kind === 'string');
  const nil = nodes.findIndex(node => node.kind === 'null');
  if (string < 0 || nil < 0 || webCalls[0].fields.some(f => f.name === 'results'))
    throw new Error('Review the pinned web search results shape');
  const integer = add({kind: 'integer'});
  const nullable = type => add({kind: 'union', variants: [type, nil]});
  const optionalText = nullable(string), optionalInteger = nullable(integer);
  const field = (name, type, optional = false) => ({name, optional, type});
  const image = add({kind: 'object', additional: null, fields: [
    field('type', add({kind: 'literal', value: 'image_result'})),
    field('image_url', string), field('source_website_url', string),
    field('thumbnail_url', optionalText, true), field('caption', optionalText, true),
    ...['image_width', 'image_height', 'thumbnail_width', 'thumbnail_height']
      .map(name => field(name, optionalInteger, true)),
  ]});
  webCalls[0].fields.push(field('results', nullable(add({kind: 'array', element: image})), true));
}
const result = {
  profile: mode === '--environments' ? 'q4t-openai-environment-types-v1' :
    mode === '--vault-credentials' ? 'q4t-openai-vault-credential-types-v1' :
    mode === '--agent-sessions' ? 'q4t-openai-agent-session-types-v1' :
    mode === '--evals' ? 'q4t-openai-eval-types-v1' :
    mode === '--chatkit' ? 'q4t-openai-chatkit-types-v1' :
    mode === '--webhooks' ? 'q4t-openai-webhook-types-v1' :
    mode === '--automations' ? 'q4t-openai-automation-types-v1' :
    mode === '--agents' ? 'q4t-openai-agent-registration-types-v1' :
    mode === '--assistants' ? 'q4t-openai-assistant-types-v1' :
    mode === '--containers' ? 'q4t-openai-container-types-v1' :
    mode === '--skills' ? 'q4t-openai-skill-types-v1' :
    mode === '--multi-agent' ? 'q4t-openai-multi-agent-types-v1' :
    mode === '--decisions' ? 'q4t-openai-decision-types-v1' :
    mode === '--live' ? 'q4t-openai-live-types-v1' : mode === '--realtime' ? 'q4t-openai-realtime-types-v1' :
    mode === '--api' ? 'q4t-openai-application-types-v1' :
      'q4t-openai-item-types-v1',
  sdk_version: '7.47.0',
  compiler_version: '5.9.3', roots, nodes,
  ...(mode === '--live' ? {http_source: {
    repository: 'openai/openai-openapi',
    revision: '926a7b8133226630bac025350e84b0ca5c31d45a',
    sha256: '718389d43b97973b8687134f17e5d4c502660538cb8207bf0617288f20819057',
    operation: 'POST /live/sessions',
  }} : {}),
  sources_sha256: Object.fromEntries([...sources].sort().map(path => [relative(sdk, path), hash(path)])),
  license_sha256: hash(resolve(sdk, 'LICENSE')),
  compiler_sha256: hash(resolve(compiler, 'lib/typescript.js')),
};
writeFileSync(resolve(output), JSON.stringify(result, null, 2) + '\n');
console.log(JSON.stringify({ output: resolve(output), nodes: nodes.length,
  sources: sources.size, roots, sha256: hash(resolve(output)) }));
