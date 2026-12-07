"""Keep the accepted tracing-era record recoverable alongside real Live business."""
import copy
import hashlib

from tools.serve_recovery import ledger, profile_mcp_codec as codec

FORMAT = 'q4t-live-profile-source-reuse-v1'
RECORD_FORMAT = 'q4t-profile-business-v23'
BETA_FORMAT = 'q4t-live-beta-profile-source-reuse-v1'
BETA_RECORD_FORMAT = 'q4t-profile-business-v24'
AGENT_RECORD_FORMAT = 'q4t-profile-business-v25'
AGENT_FORMAT = 'q4t-agent-profile-source-reuse-v1'
MULTI_AGENT_OUTPUT_TYPES = ('multi_agent_call', 'multi_agent_call_output')
AGENT_REFRESH = 'q4t-agent-profile-requalification-v1'
REGISTRATION_RECORD = 'q4t-profile-business-v26'
REGISTRATION_FORMAT = 'q4t-agent-registration-profile-source-v1'
SESSION_RECORD = 'q4t-profile-business-v27'
SESSION_FORMAT = 'q4t-agent-session-profile-source-v1'
VAULT_RECORD = 'q4t-profile-business-v28'
VAULT_FORMAT = 'q4t-agent-vault-profile-source-v1'
WORKSPACE_RECORD = 'q4t-profile-business-v31'
WORKSPACE_FORMAT = 'q4t-agent-workspace-source-v1'
ARTIFACT_RECORD = 'q4t-profile-business-v32'
ARTIFACT_FORMAT = 'q4t-session-artifact-source-v1'
MANAGED_TOOL_RECORD = 'q4t-profile-business-v33'
MANAGED_TOOL_FORMAT = 'q4t-managed-session-tools-source-v1'
CHATKIT_IMAGE_DOMAINS_RETAINED_RECORD = 'q4t-profile-business-v168'
CHATKIT_IMAGE_DOMAINS_RETAINED_FORMAT = 'q4t-chatkit-image-domains-retained-v1'
CHATKIT_IMAGE_DOMAINS_RETAINED_RECEIPT = 'chatkit-image-domains-retained.json'
CHATKIT_IMAGE_DOMAINS_RETAINED_ACCEPTANCE = '2dfe4618b539656d42cc93142440d23ca52394380baa15a09cb2589e4b4a3589'
CHATKIT_IMAGE_DOMAINS_RETAINED_WITNESSES = {
    'primary': '03cf51ec347cb733fcc9926d150cb60b396587d3e46e8ea40399ea38f5229a73',
    'light': '0eac23273bcb60fe858904c5940c123cd419429a5ca7466d4b8d86331b48af63',
}
CHATKIT_IMAGE_DOMAINS_RETAINED_REVIEWED = {
    'primary': '832dca44a4dc27d10605ad1ee8be3d0d42fb0c52851e4a85f553858e85f00f97',
    'light': 'b28589481a425be99e1bdbd1dc34e70b3cca8787d9a038cccd05c0e1a203f965',
}
CHATKIT_IMAGE_DOMAINS_PRIMARY_RECORD = 'q4t-profile-business-v169'
CHATKIT_IMAGE_DOMAINS_PRIMARY_FORMAT = 'q4t-chatkit-image-domains-primary-v1'
CHATKIT_IMAGE_DOMAINS_PRIMARY_RECEIPT = 'chatkit-image-domains-primary.json'
CHATKIT_IMAGE_DOMAINS_PRIMARY_ACCEPTANCE = '1b076b3748745b8a95f9ddfc52a7eceddc92db17fe7ed15481566219788db9ae'
CHATKIT_IMAGE_DOMAINS_PRIMARY_WITNESSES = {
    'primary': '22eb30cb9026bc4a94bf1080789fa7d46227f659a7fc116195614b3732eeada0',
    'light': '5635aca86656eb04f3df30044ad79bc3243c6394dc94e670869b64d17262dd8f',
}
CHATKIT_IMAGE_DOMAINS_PRIMARY_REVIEWED = {
    'primary': 'b618dc00149c4ab63cee48c31343de0472632a5eabdd0d839242d46f668b032c',
    'light': '3409691890b76e43033c8bcfe3c396be96d48732d14b75c1540d9fb708b09d8f',
}
REALTIME_CREDENTIAL_RETAINED_RECORD = 'q4t-profile-business-v166'
REALTIME_CREDENTIAL_RETAINED_FORMAT = 'q4t-realtime-credential-response-retained-v1'
REALTIME_CREDENTIAL_RETAINED_RECEIPT = 'realtime-credential-response-retained.json'
REALTIME_CREDENTIAL_RETAINED_ACCEPTANCE = '97b0fe69200ae1ba95ec0078f3969f781f6c7d770b2f07c1a37d2b58db2185ca'
REALTIME_CREDENTIAL_RETAINED_WITNESSES = {
    'primary': '8e7552a2a3e5696b6d6923e072e3b9ae42766b5956718351168c06212450f48d',
    'light': '7223a0847bec17c0c4035f5f2a2ca04dfe7bee7987fc67d00af1aa3af47b7ecc',
}
REALTIME_CREDENTIAL_RETAINED_REVIEWED = {
    'primary': '7273d4aaffab593aa1beec88bba42e3e3a300b872443d4287521bcd87d3c4650',
    'light': '0a18b1af447a55b04d2ed254bbe9242fbfa97580f3e97d395c1cf959d52e50e6',
}
REALTIME_CREDENTIAL_PRIMARY_RECORD = 'q4t-profile-business-v167'
REALTIME_CREDENTIAL_PRIMARY_FORMAT = 'q4t-realtime-credential-response-primary-v1'
REALTIME_CREDENTIAL_PRIMARY_RECEIPT = 'realtime-credential-response-primary.json'
REALTIME_CREDENTIAL_PRIMARY_ACCEPTANCE = 'f07e5da17be3b5583dd58157ee379279adb601a9a3ea745072288dd3237bc6c0'
REALTIME_CREDENTIAL_PRIMARY_WITNESSES = {
    'primary': '17845cc02657dcf0d10b32e9d735443630274318be19abffe0c40b859d90a63a',
    'light': '4cd39446082fe8475f7af7ba5ffb05b915c30cd7eb2af3859053a52ff361b104',
}
REALTIME_CREDENTIAL_PRIMARY_REVIEWED = {
    'primary': '6cfe685883ba3be83f61fc8c9c89ec374fbc6cae28d2595c019b860b826c4b87',
    'light': '6f52aa1ad51c830954202d5ce650528eaea32d526033b6ab8a675f2f0fe173b8',
}
WORD_AUDIO_RETAINED_RECORD = 'q4t-profile-business-v164'
WORD_AUDIO_RETAINED_FORMAT = 'q4t-word-audio-retained-v1'
WORD_AUDIO_RETAINED_RECEIPT = 'word-audio-retained.json'
WORD_AUDIO_RETAINED_ACCEPTANCE = '2c0dac14cffe01589b0e919be1bb6c08bf5ce0fe7b7d883e4844f0f3c02d45fb'
WORD_AUDIO_RETAINED_WITNESSES = {
    'primary': '32fc44730924ffef22b845294774725162404668b686e21a7db27f7cf84a7a0e',
    'light': '75af10b831c4f84df115d37709df39236cef7ccac8e4837d3a33ee8eb344a7f9',
}
WORD_AUDIO_RETAINED_REVIEWED = {
    'primary': '09ce24748caf91757c22cd4da14a74c8919d98568165247c561a2adf6712e353',
    'light': '489b96eeb138c61ea4f8dd3adba27df8b5b238bb69bd19d2f0bd80df951214b0',
}
WORD_AUDIO_PRIMARY_RECORD = 'q4t-profile-business-v165'
WORD_AUDIO_PRIMARY_FORMAT = 'q4t-word-audio-primary-v1'
WORD_AUDIO_PRIMARY_RECEIPT = 'word-audio-primary.json'
WORD_AUDIO_PRIMARY_ACCEPTANCE = '3d08365f7e87da824556feb8b8bfd7686531b912320f370460d5838fe3fcd7d8'
WORD_AUDIO_PRIMARY_WITNESSES = {
    'primary': 'ef8488c2c4a0b7ca4ea22d1b7ae3a3698c042e2e98a3c0c78170165ec623a4bf',
    'light': 'e6927be0816ae9033be0d4729844d5e1677af9c1a535b78bacfaf229c6eea817',
}
WORD_AUDIO_PRIMARY_REVIEWED = {
    'primary': 'e56e0662afa88b1a85d6e132cd4c721ab41e45723b67c0dec91819eec05beaf6',
    'light': '0b70324c0c5f5851dbcdcbbdc08506bbc3b21fcd375c6024152eb3ab3ddb3004',
}
CHATKIT_SCOPE_RETAINED_RECORD = 'q4t-profile-business-v162'
CHATKIT_SCOPE_RETAINED_FORMAT = 'q4t-chatkit-scope-retained-v1'
CHATKIT_SCOPE_RETAINED_RECEIPT = 'chatkit-scope-retained.json'
CHATKIT_SCOPE_RETAINED_ACCEPTANCE = 'd7516571d56f0e32312d997030593ec51aa3c6067ca9c5f93bf6f99b97c42031'
CHATKIT_SCOPE_RETAINED_WITNESSES = {
    'primary': 'c21b157609ccf764cea1301f678e53fc683018d509a79266e312e7c734e552f5',
    'light': '7711ce2e306f84a59c8d7a201c2f305eff6b1a9fc9bf63ea2d89ba58ee75a9fd',
}
CHATKIT_SCOPE_RETAINED_REVIEWED = {
    'primary': 'b46e87d47a057b406ca2e8bf51b982aaf6a3285b21879456d3bf8f6d6ab07491',
    'light': '95dc0c4783901d1ba8676ab92e6a907bcae3d3e3e09652cee5be1e441278854a',
}
CHATKIT_SCOPE_PRIMARY_RECORD = 'q4t-profile-business-v163'
CHATKIT_SCOPE_PRIMARY_FORMAT = 'q4t-chatkit-scope-primary-v1'
CHATKIT_SCOPE_PRIMARY_RECEIPT = 'chatkit-scope-primary.json'
CHATKIT_SCOPE_PRIMARY_ACCEPTANCE = 'f97801bdce91a25595157cc94d271a9cca1786c4fdc9e2fcae268af50ed455f4'
CHATKIT_SCOPE_PRIMARY_WITNESSES = {
    'primary': '60372899987314227efa88d09829fa840bac74d0db0ceb31a167efdea30cc522',
    'light': '4415d41a1127fbd55e7a99c65432c6d84700341e921d6670fd080f97c66e127a',
}
CHATKIT_SCOPE_PRIMARY_REVIEWED = {
    'primary': '981abf73c96c2272d22ac5b0a196716b89d579b9390d6ba3e4034f77e2e6ca83',
    'light': '1f51aa279f824c50d85bbc837363222326ffdb628dab6f743cd79aab01fca7cc',
}
CHATKIT_STATUS_RETAINED_RECORD = 'q4t-profile-business-v160'
CHATKIT_STATUS_RETAINED_FORMAT = 'q4t-chatkit-status-retained-v1'
CHATKIT_STATUS_RETAINED_RECEIPT = 'chatkit-status-retained.json'
CHATKIT_STATUS_RETAINED_ACCEPTANCE = 'e6df1ada9c63c92ee26ebb5bffb09214038487f531ea24ff23fb13edfe78ee7b'
CHATKIT_STATUS_RETAINED_WITNESSES = {
    'primary': '931a9e85964a39a711b06a95d52dd3b619caef65728444a6db4fad961aa4b4b6',
    'light': 'fafdb4d04af9c3e87a3653b85583d422f696974ad13a0860e03ee547ebf6148b',
}
CHATKIT_STATUS_RETAINED_REVIEWED = {
    'primary': '7d9622aed4522c11633e2b292fbf8188969820610e61e5d5e0a122878add4dd2',
    'light': '51b33643d819989538f9399fca84e308b27d1cad0c1317eb746663a14efb25df',
}
CHATKIT_STATUS_PRIMARY_RECORD = 'q4t-profile-business-v161'
CHATKIT_STATUS_PRIMARY_FORMAT = 'q4t-chatkit-status-primary-v1'
CHATKIT_STATUS_PRIMARY_RECEIPT = 'chatkit-status-primary.json'
CHATKIT_STATUS_PRIMARY_ACCEPTANCE = '727deb5e3cc6e9e77e54175037f0114df27351ca50b699d480766e2320542e3d'
CHATKIT_STATUS_PRIMARY_WITNESSES = {
    'primary': '652adb9b9b697f000499aa73cd2dedc4bc96d9aa0e901e585a3eda0bc90e59e7',
    'light': 'b4b2599fdeff154a1f8a38df1628d5ce17d3d228c8aa1cb227133f2860f097e4',
}
CHATKIT_STATUS_PRIMARY_REVIEWED = {
    'primary': '1fb846f3c1b9713f80e95f661b12f5a162917f1bbee166ba8e952efcfcb45b96',
    'light': '691946a6b726a517d3825516a504c692d29f4ce703fef816c9e1ba115137a846',
}
EVAL_LABEL_RETAINED_RECORD = 'q4t-profile-business-v158'
EVAL_LABEL_RETAINED_FORMAT = 'q4t-eval-label-retained-v1'
EVAL_LABEL_RETAINED_RECEIPT = 'eval-label-retained.json'
EVAL_LABEL_RETAINED_ACCEPTANCE = 'e93c3080920ab9e3ab0afbe8cff5554f16c67bf996a965904e1d69a6437c0ac6'
EVAL_LABEL_RETAINED_WITNESSES = {
    'primary': 'c31a05e6a2c983f5d2a47159f860d5243885b65872c325ca5a36462f969079c2',
    'light': 'bd18090086888c2cd63a33ff199c0ceed1fc629f3d6e637c6c290548bd7b5b7e',
}
EVAL_LABEL_RETAINED_REVIEWED = {
    'primary': 'a12883c2db85a8efae78f72c57a2ad478035fa38a131158f06c8068517473db0',
    'light': '79f6afca9a61839f2dc3ab94b6aebe6798096a98614d16b94f070361f71cea20',
}
EVAL_LABEL_PRIMARY_RECORD = 'q4t-profile-business-v159'
EVAL_LABEL_PRIMARY_FORMAT = 'q4t-eval-label-primary-v1'
EVAL_LABEL_PRIMARY_RECEIPT = 'eval-label-primary.json'
EVAL_LABEL_PRIMARY_ACCEPTANCE = '8b8ed895778dbb8c47f3a901af1641dc725726910cbcf24c1384ccccb16c30ff'
EVAL_LABEL_PRIMARY_WITNESSES = {
    'primary': '265c7737ff1ca156fd55aeef8c08bb29ebea8484e4bb0f58fa9c7185d9d15ff4',
    'light': '3f3fc2fd1c911193bba2e9e3acf22b956e6784dadea2a9a2cbddb1bffa2e4876',
}
EVAL_LABEL_PRIMARY_REVIEWED = {
    'primary': 'bd787028d027a69aa9ef42541e75d0a7c5607c7148ff6411439ebf3ee8b90c7f',
    'light': 'e4d999a76598e7d9e0e7a8fdb8bcaf64a42cec967dc5b09038b4084641986d83',
}
EVAL_RUN_FROZEN_RANGE_RECORD = 'q4t-profile-business-v157'
EVAL_RUN_FROZEN_RANGE_FORMAT = 'q4t-eval-run-frozen-range-v1'
EVAL_RUN_FROZEN_RANGE_RECEIPT = 'eval-run-frozen-range.json'
EVAL_RUN_FROZEN_RANGE_ACCEPTANCE = '4c24b676cb26dfede2c7f3a3f9a1dce3af19718a33f289092c64e365a12e75e1'
EVAL_RUN_FROZEN_RANGE_WITNESSES = {
    'primary': '699135347af0aabba1850cb355713794ae36e1af9cc37ee32b128602febac619',
    'light': 'a0a284d2f6e574677ac7f4a4c02ad5f532203f3686aa1baf3b6922261764913f',
}
EVAL_RUN_FROZEN_RANGE_REVIEWED = {
    'primary': '1c1e88b2078cfe8586f65ddb41cab1ca81ea7ba16f17849189bba86c3a1a4006',
    'light': '63baa6503616132674eeb72afaa631038025062b2d24073dfd2463e128d1a3d9',
}
EVAL_RUN_ADMISSION_RECORD = 'q4t-profile-business-v156'
EVAL_RUN_ADMISSION_FORMAT = 'q4t-eval-run-admission-v1'
EVAL_RUN_ADMISSION_RECEIPT = 'eval-run-admission.json'
EVAL_RUN_ADMISSION_ACCEPTANCE = 'deafbe9be984f5d6ab39731699592932f1d4a528bfd5dc962774f683095a1417'
EVAL_RUN_ADMISSION_WITNESSES = {
    'primary': '08daec81739887b6845e9287594fb0561cc5a8f1038645dabf497dc867d4b1dd',
    'light': '229971fdf16ce99bb712031d3c16fc2f17ef9ab5aea8f2d735b3d424e912f78b',
}
EVAL_RUN_ADMISSION_REVIEWED = {
    'primary': 'c7947e0f9c58cc3bb9889f2cf1f4944ef1dfa8c0eea13618dfea272fa3296ed7',
    'light': 'b17a79ac45e9d706d1d4066d5bbc1ae17fdba687a89b0b3f8875324dd731aed4',
}
EVAL_SCORE_RANGE_RECORD = 'q4t-profile-business-v155'
EVAL_SCORE_RANGE_FORMAT = 'q4t-eval-score-range-v1'
EVAL_SCORE_RANGE_RECEIPT = 'eval-score-range.json'
EVAL_SCORE_RANGE_ACCEPTANCE = '4ff189e91dec3ac8c32f86099513ad1095d79ee3b0db5cb85d6d806166bf2754'
EVAL_SCORE_RANGE_WITNESSES = {
    'primary': 'be0c0307f36b972d480f6ada132b8fe91ce07e38a7bb6810bed28c4c789e1075',
    'light': '7a567dce62081ed29e9704f15e5670b56bad811232010f7d448cdcce45098047',
}
EVAL_SCORE_RANGE_REVIEWED = {
    'primary': '9df589d3486699dee5b8d636280e51b1752b6ea2084cfd08e2a741b3fde2c935',
    'light': '698fe45bcfd7f1c24dc9c6e3660cd5e45079d7b8577545db0ac5abf477bccc04',
}
CHAT_MEDIA_SOURCE_RECORD = 'q4t-profile-business-v154'
CHAT_MEDIA_SOURCE_FORMAT = 'q4t-chat-media-source-errors-v1'
CHAT_MEDIA_SOURCE_RECEIPT = 'chat-media-source-errors.json'
CHAT_MEDIA_SOURCE_ACCEPTANCE = '42b34babc42099641760daa3cc20b9577caa3f7d79491a9285f480852f8c3e1e'
CHAT_MEDIA_SOURCE_WITNESSES = {
    'primary': 'e46c8c8b42409a7433fbb7e8a0fcf6b16435591f1fa0b43ec55eb24daa73c1eb',
    'light': 'ebbe190ece2d870edc9fbcba98a443c08826a91b116f33caf3962e8091c76854',
}
CHAT_MEDIA_SOURCE_REVIEWED = {
    'primary': '8f2ea7f3aae19d03b6dfe34573c31987ca99ad91de85a6ca6fbf5f3db555aeb7',
    'light': '81999cf896aced2324b1ba096e24add3fcebf8ccab05a5d7ec672ceb29cb9603',
}
MEDIAWIKI_LAG_RECORD = 'q4t-profile-business-v153'
MEDIAWIKI_LAG_FORMAT = 'q4t-web-mediawiki-lag-source-v1'
MEDIAWIKI_LAG_RECEIPT = 'mediawiki-replica-lag.json'
MEDIAWIKI_LAG_ACCEPTANCE = '7c93791d418154883feeff376a6db9ac013a1d9d43cfaf9132a15ead57df21de'
MEDIAWIKI_LAG_WITNESSES = {
    'primary': 'c6f3f059eeb5b7d972155154202c3eab6272ba0fa9f26ece0752712bc0a732c1',
    'light': '26aaaefb41506b9628b165b109451a36609cf181dc1ff717a153074428ff78d3',
}
MEDIAWIKI_LAG_REVIEWED = {
    'primary': '0c47a661ee0f5ba0f36f3fc198f1ad413f070f105d2cb8abaac468837faca034',
    'light': '1e61ce77d38bac4a36daa017cd5cf9047e0dd92114aecc3e75fbb62007e76161',
}
MEDIAWIKI_FULLTEXT_RECORD = 'q4t-profile-business-v152'
MEDIAWIKI_FULLTEXT_FORMAT = 'q4t-web-mediawiki-fulltext-source-v1'
MEDIAWIKI_FULLTEXT_RECEIPT = 'mediawiki-fulltext.json'
MEDIAWIKI_FULLTEXT_ACCEPTANCE = 'd0408bc9023d7a4552dccc884ecb43e267892f7f2e5b81b958a5c17b8312904a'
MEDIAWIKI_FULLTEXT_WITNESSES = {
    'primary': '906d788f8c036a5f5bebd3cf458cb7e32198f0597f58e1431ba4e49bfd860b6d',
    'light': '8e3dd0030d862cc38ad3a9262419181cf9689e66f0a1b987b4e30d3ac8879258',
}
MEDIAWIKI_FULLTEXT_REVIEWED = {
    'primary': '45788e24ffb7ab08e1cce45c24879655da4be4d2b2332cc17395db47cabfed7d',
    'light': '855514769079a639abc520204f1668c0470b92116310ec19e70aed0d7c84e203',
}
CHATKIT_ATTACHMENT_PROJECTION_RECORD = 'q4t-profile-business-v151'
CHATKIT_ATTACHMENT_PROJECTION_FORMAT = 'q4t-chatkit-attachment-projection-source-v1'
CHATKIT_ATTACHMENT_PROJECTION_RECEIPT = 'chatkit-attachment-projection.json'
CHATKIT_ATTACHMENT_PROJECTION_ACCEPTANCE = 'f6d59fe7a9bc3520b11b3bbb55c2cca62cde2c369662443e127232acb9001ea3'
CHATKIT_ATTACHMENT_PROJECTION_WITNESSES = {
    'primary': '0519dd1e76f2dad3cb43318300c8cfe9d3d62916298bbd74fa43ecc6b42ce925',
    'light': '985237fe610514002b360f7da8cacda72f7a7613668af1c8151a17a9cf97b059',
}
CHATKIT_ATTACHMENT_PROJECTION_REVIEWED = {
    'primary': '395cda991dd7151714f214e0c1e999465d9f46457f7d559d6644176e31b59d07',
    'light': '69fc575d1dd051d10c59b035b3295af3473236fb6f8d9fdb811a5c846cf83879',
}
CHATKIT_THREAD_METADATA_RECORD = 'q4t-profile-business-v150'
CHATKIT_THREAD_METADATA_FORMAT = 'q4t-chatkit-thread-metadata-source-v1'
CHATKIT_THREAD_METADATA_RECEIPT = 'chatkit-thread-metadata.json'
CHATKIT_THREAD_METADATA_ACCEPTANCE = '7093a1d7834e022d481bd227cc29f8f4264a92f09121f4a98a62b2c39caf4105'
CHATKIT_THREAD_METADATA_WITNESSES = {
    'primary': '11c89d69babeabef21abbb865bb3a0c0ade463ff6f738254fcc0258330c7f8a8',
    'light': '6da43ad47b5fe22f67ec78320ba1d526e3dc47e2d118bdd35ee23550bc428022',
}
CHATKIT_THREAD_METADATA_REVIEWED = {
    'primary': '57e6a3da54c2925f482e2a391ce902451634605ffb5f2c3157d4c74f560013e0',
    'light': '926f549b07fbf07ee59e036e9a2d23ad9038f42d951daa42fadb155d823a8cd1',
}
CHAT_AUDIO_PARTS_RECORD = 'q4t-profile-business-v149'
CHAT_AUDIO_PARTS_FORMAT = 'q4t-chat-audio-parts-source-v1'
CHAT_AUDIO_PARTS_RECEIPT = 'chat-audio-parts.json'
CHAT_AUDIO_PARTS_ACCEPTANCE = '769f50dc5cc8602c086fc8de1127c3f3f8d1cfd20eae7cc4ada2ef296d974f68'
CHAT_AUDIO_PARTS_WITNESSES = {
    'primary': '2dce31919276ab8098a769b66517a583fee319ca725fa725c7056223affa57e0',
    'light': '797dfb459288ef458db2a682f8c0e7540834bd87d8825ebc45bfc1afae2d97c8',
}
CHAT_AUDIO_PARTS_REVIEWED = {
    'primary': 'f3b94d6914aa971a2727867feb72c2f0126a6e0e90d3ff95e56cbbb93fd920ee',
    'light': '765d8effbd5096b53d15985b5d3d57d4897c523671050d7790c7b3e3765cbd03',
}
CACHED_BATCH_OUTPUT_RECORD = 'q4t-profile-business-v148'
CACHED_BATCH_OUTPUT_FORMAT = 'q4t-cached-batch-output-source-v1'
CACHED_BATCH_OUTPUT_RECEIPT = 'cached-batch-output.json'
CACHED_BATCH_OUTPUT_ACCEPTANCE = '7954f6450cdc5ec14178ac94bfdea9c17c9806e8a718c605692e95a07996515f'
CACHED_BATCH_OUTPUT_WITNESSES = {
    'primary': '6ab9ed80f45018b816c0fd9adb30688a98b68585a0612845009560e35b2d1d00',
    'light': '3ca16189e92ddfbf7c66fbbd5b1da6eda4b9148e901965ca6d1a5441c1680be1',
}
CACHED_BATCH_OUTPUT_REVIEWED = {
    'primary': '1d5c18093a078563571b7afcfd229367fcf135a096bbef8b6cb8486aa51a11d9',
    'light': '0f1d179de7b413e422d74dbaf2546e614170987d51130257ba1fa55b3112002e',
}
TEXT_PREFILL_HANDOFF_RECORD = 'q4t-profile-business-v147'
TEXT_PREFILL_HANDOFF_FORMAT = 'q4t-text-prefill-handoff-source-v1'
TEXT_PREFILL_HANDOFF_RECEIPT = 'text-prefill-cache-handoff.json'
TEXT_PREFILL_HANDOFF_ACCEPTANCE = '507042ad781627ea0364b1fff88b96226b04cd5eab1f8b597aea5cd91a148ab8'
TEXT_PREFILL_HANDOFF_WITNESSES = {
    'primary': '86a6c8bf859077956468f4abd00feba33668a085ee15f87fc342fd9e1ec75f1c',
    'light': '2ad6a27bf5adbaeb8265121b4c3b1f0efdb644ef0bf1b363754edc8cd301def6',
}
TEXT_PREFILL_HANDOFF_REVIEWED = {
    'primary': '98ab37abb2bf88b2d8aed0972f2fee8507630078533761b895dbe08878f0c2a2',
    'light': '31bc918d61caf9a9fa1868701aacd8e677d629c12d69494a3575af0a300a5c69',
}
SPEECH_REQUEST_SAMPLING_RECORD = 'q4t-profile-business-v146'
SPEECH_REQUEST_SAMPLING_FORMAT = 'q4t-speech-request-sampling-source-v1'
SPEECH_REQUEST_SAMPLING_RECEIPT = 'speech-request-sampling.json'
SPEECH_REQUEST_SAMPLING_ACCEPTANCE = 'febe611cb1454d2471e7b802ffcf43973c8e4613b83dcead6db8d122c4e97136'
SPEECH_REQUEST_SAMPLING_WITNESSES = {
    'primary': 'ef22da8b7fab6eac52b4dbd3d04ddbbc45f7f524b23e46609835e91b0d716f45',
    'light': 'a47eee62b4e0cb27772c7766478e0b774e071e1d7dc067b953b46110b6068000',
}
SPEECH_REQUEST_SAMPLING_REVIEWED = {
    'primary': '48c2055b263b00a7cbf6929c238203695b49d4c1f865d4677ed54a54aefcbfbc',
    'light': '22eb44793e379d08c7037fbc102522f288eccd2f58b6c594e18087622f96445c',
}
LEGACY_TOOL_HISTORY_RECORD = 'q4t-profile-business-v145'
LEGACY_TOOL_HISTORY_FORMAT = 'q4t-legacy-tool-history-source-v1'
LEGACY_TOOL_HISTORY_RECEIPT = 'legacy-tool-history-source-fields.json'
LEGACY_TOOL_HISTORY_ACCEPTANCE = 'e29a46855063e989458c8a1bcc4a51014f867a22cbcd4449b295aee2c5352bc1'
LEGACY_TOOL_HISTORY_WITNESSES = {
    'primary': '6d0dc7a5959ed6a848ec248a358bba57b9416c182dca731dfeb0e5b52b434853',
    'light': '06ef4ba93a18856fcd34dc1957ed8a96a566a4e80a6b2b563f8dbf79e9602617',
}
LEGACY_TOOL_HISTORY_REVIEWED = {
    'primary': '15f38bd845edddfecbcbdbe25058f0e4841055f48a6f24f17b894193fb5340c3',
    'light': '0e0a61709100b61a915207b49bb9d92a08d2b2e0df6347c4ded3e0c1e13c1a0f',
}
CHAT_TOOL_HISTORY_ERRORS_RECORD = 'q4t-profile-business-v144'
CHAT_TOOL_HISTORY_ERRORS_FORMAT = 'q4t-chat-tool-history-errors-source-v1'
CHAT_TOOL_HISTORY_ERRORS_RECEIPT = 'chat-tool-history-error-paths.json'
CHAT_TOOL_HISTORY_ERRORS_ACCEPTANCE = 'e1af07ae1ae7f853d8e33ad697770a0e48e1f27fb2f78494649a8f2be9435d40'
CHAT_TOOL_HISTORY_ERRORS_WITNESSES = {
    'primary': '4515c1418275fba6146d25bdea563ddd7066ba26ecc88fec83e7ed51f29dbc47',
    'light': '69092e0e94de71b0fb17f7841a210a0cd0b3cf501804a9745efa959cdcddf6e8',
}
CHAT_TOOL_HISTORY_ERRORS_REVIEWED = {
    'primary': '8b281736346078b3c745df8851c00c8f75e592094ddca74fc11dd4a934681015',
    'light': 'f6c3bb41b539547087020db668f2b9d5c64d2206ff4199d823bab8b62a560a81',
}
SPEECH_WEIGHT_UPLOAD_RECORD = 'q4t-profile-business-v143'
SPEECH_WEIGHT_UPLOAD_FORMAT = 'q4t-speech-weight-upload-source-v1'
SPEECH_WEIGHT_UPLOAD_RECEIPT = 'speech-weight-upload-headroom.json'
SPEECH_WEIGHT_UPLOAD_ACCEPTANCE = 'b8c8af6313bef3afd5c7d9d1ae2ae577a68ff07c070af9cd760702037184a670'
SPEECH_WEIGHT_UPLOAD_WITNESSES = {
    'primary': 'f9a0dd0ecb1ef82b418e7c01804d85151430f9d3c27d8e9621bc3c3019d365ee',
    'light': '2cea314f302f4c7a28c3691a500ab67381cc194e6b7869f969dd43f8801501b1',
}
SPEECH_WEIGHT_UPLOAD_REVIEWED = {
    'primary': 'f3453bdb3850748fb3e6f72bbb88e774ecfaa43661abc216f4221aa34d68c7ff',
    'light': '3431908cc2d4a721a516f8d91f16908553ed3a9f79f600fec452c6163edd8d21',
}
FILE_EXPIRATION_RECORD = 'q4t-profile-business-v142'
FILE_EXPIRATION_FORMAT = 'q4t-files-expiration-source-v1'
FILE_EXPIRATION_RECEIPT = 'files-json-expiration.json'
FILE_EXPIRATION_ACCEPTANCE = 'bf7b3e8a8bc4a06e4a8148d3b521af8069202c4291fa99f6f18059d0ad65bf1a'
FILE_EXPIRATION_WITNESSES = {
    'primary': 'aba88c62660df5705c9e5c705c3d3403edabf492bb22a854dba694d6641f93d1',
    'light': '4479de5f4193d107194b41efadf5c930434780bfa87d4b95f67aca5f6a3e5d5a',
}
FILE_EXPIRATION_REVIEWED = {
    'primary': '161ac82f7b43364bcd5c201ba2c7dc84a9be9f21870012a121c4190d8b4ab949',
    'light': 'e24c08bad781911e52df7fd40698744988f5b49afae1d4f317f9a0cbefea95e4',
}
CHATKIT_COMMIT_RECORD = 'q4t-profile-business-v141'
CHATKIT_COMMIT_FORMAT = 'q4t-chatkit-commit-source-v1'
CHATKIT_COMMIT_RECEIPT = 'chatkit-commit-outcome.json'
CHATKIT_COMMIT_ACCEPTANCE = 'c9274f37c1809bc8e32fd091567b9a77e9d0d55d7be244d7f66a84dfb015cb1a'
CHATKIT_COMMIT_WITNESSES = {
    'primary': '0ec2df3e05d2eb17c4f75843abfa377900d37ebfb393c397a7592632149e72a5',
    'light': 'e6a18c837ed5647fe1e68346c42dd64e170c5068ef9ad354b32dce7312883d12',
}
CHATKIT_COMMIT_REVIEWED = {
    'primary': '21575ae795cc3fb201db0ef225cc47a27a7c49413eeef7508ded84998fa84075',
    'light': 'd6b31faac9391f68ec49a91eb889e9349627af1e7a8c16569c1b62883e0a8fdc',
}
AMBIGUOUS_WRITE_RECORD = 'q4t-profile-business-v140'
AMBIGUOUS_WRITE_FORMAT = 'q4t-ambiguous-write-source-v1'
AMBIGUOUS_WRITE_RECEIPT = 'ambiguous-write-retry.json'
AMBIGUOUS_WRITE_ACCEPTANCE = 'ef759147804851bf004d8ee2fc9d289c5f04a7dbd547b00e3536946dac96b8e7'
AMBIGUOUS_WRITE_WITNESSES = {
    'primary': 'e9cac4aab0791bcf094485bc6c09be65cb38ec262f9dee30c70a1d3a45bfa315',
    'light': 'd64349aa7ffb3cfdf68c55da85c315b574d313c6808d1cab54fdb4176192bc6f',
}
AMBIGUOUS_WRITE_REVIEWED = {
    'primary': '4da7efa2092228896e5df23b0979eb8832839e9fe50e604e7ed19c3d910179a1',
    'light': '84d85ff2f8316b611eaba35923e3d36c86ec1d445d25704cb12dc77a8a0e1db5',
}
STORE_INITIALIZATION_RECORD = 'q4t-profile-business-v139'
STORE_INITIALIZATION_FORMAT = 'q4t-object-store-initialization-source-v1'
STORE_INITIALIZATION_RECEIPT = 'object-store-initialization.json'
STORE_INITIALIZATION_ACCEPTANCE = '33e3ec91362c1321ec28c3b2450c228f82edf5d1319ad4433a69669872bd0a83'
STORE_INITIALIZATION_WITNESSES = {
    'primary': 'fb85a4e3391249c77903872c61bf16abf2008298ca7318f868a0f1f58cd20156',
    'light': 'e4597a2530a738480fc48e7186ed8f3c71451ba64683deec8a6f29ee3910c8cb',
}
STORE_INITIALIZATION_REVIEWED = {
    'primary': 'bf9cfca5bf9fd9e421309b38a7b13d9bfdcd2a13b2831ad0ef6b1a4467dffef3',
    'light': '827ef1c9efca9a844b60c8b29277d0549e531a3537fb0c444ee9b2de586a6a0a',
}
RESPONSES_BUDGET_RECORD = 'q4t-profile-business-v138'
RESPONSES_BUDGET_FORMAT = 'q4t-responses-input-budget-source-v1'
RESPONSES_BUDGET_RECEIPT = 'responses-input-budget.json'
RESPONSES_BUDGET_ACCEPTANCE = '935cfbffa880ce89b9b0f764117b5ada29c4548b3c308e2383efc887d321d114'
RESPONSES_BUDGET_WITNESSES = {
    'primary': '138867c3b14f7f79d72abdf0dfadbb63d058637f5eaabfb95a306410c1e825e2',
    'light': '0a2d8e3064166da5d15e886e223e3dd299c77b4efe548ebbd332f75cc832571b',
}
RESPONSES_BUDGET_REVIEWED = {
    'primary': '0020d3211e7713b570d8675aa233dccd1a5f0d5c289ea1a2cc9e5c7a8c852c58',
    'light': '435545792d37bd2cbea5667f9377665773c04e7ef240416e08d314f5200954b7',
}
HOSTED_HISTORY_RECORD = 'q4t-profile-business-v137'
HOSTED_HISTORY_FORMAT = 'q4t-responses-hosted-history-source-v1'
HOSTED_HISTORY_RECEIPT = 'responses-hosted-history.json'
HOSTED_HISTORY_ACCEPTANCE = '7ffac8e88ae5997ad51e580883cb92d0245a2bf422b29e2048115885501279d9'
HOSTED_HISTORY_WITNESSES = {
    'primary': 'c518ae079cd0c1b7ccbc1a56fcfef4cfcb03f4ab079681000afe6252215666ba',
    'light': 'b9d8d6366cc27035285015849da4fa39c7d55e4cff95e28da1d3c3aa32cdf59b',
}
HOSTED_HISTORY_REVIEWED = {
    'primary': 'f2b9ffbca0f7e0fdb77ee4f1ddd1fd28f952bb5ec0b1998eb2a31eb5cf2cae67',
    'light': '9fa82787669f051fe97b942f29c129cff2a78f3c8f4a20a55761118cc66928a8',
}
CHATKIT_HISTORY_RECORD = 'q4t-profile-business-v136'
CHATKIT_HISTORY_FORMAT = 'q4t-chatkit-call-history-source-v1'
CHATKIT_HISTORY_RECEIPT = 'chatkit-call-history.json'
CHATKIT_HISTORY_ACCEPTANCE = '5e3645b9c80c68d4b9fc87510c89da5609dff71480fc3ca1803eee5a533c9f6f'
CHATKIT_HISTORY_WITNESSES = {
    'primary': '040a93ad76b76ae5e83f1aa00a7e3682e477bb01099b5a13140d7da147eab50a',
    'light': '63fa5d58e220d5c3e435087df4a68c08b8f6828c691330ca5714250bbdf212eb',
}
CHATKIT_HISTORY_REVIEWED = {
    'primary': 'f781b1a65ecf5684ee5a4695b2b56760e372c615b2f6a8c079cc1f525feafc0c',
    'light': 'b6b8b933f8259a18d0b111f4237e8b641ed0afb387979014e97b56eb7f2e733e',
}
FRAMING_RECORD = 'q4t-profile-business-v135'
FRAMING_FORMAT = 'q4t-response-framing-source-v1'
FRAMING_RECEIPT = 'response-framing.json'
FRAMING_ACCEPTANCE = 'b72bc2681e8b89f1eeb02fafd76f57828bdcb1688ef7757863346cee5c9c3eff'
FRAMING_WITNESSES = {
    'primary': 'bd1a050ec73f6d67127e31fe28ffb82ab12719ee5e09cb52acdca204dd0ca0b6',
    'light': '774f21a74a07c4b00ab82304374dfaacfe82e1e5da92142048c198d4bb49beff',
}
FRAMING_REVIEWED = {
    'primary': 'a8c867aaa5a969871925b5984e3da1f551c6153eb081e93e9b4cbc221f1c5517',
    'light': '218592955508d9017badad87d3f12cc97aa6d36fc24d88a63bd78cf4554dac15',
}
ASSET_MEMORY_RECORD = 'q4t-profile-business-v134'
ASSET_MEMORY_FORMAT = 'q4t-optional-asset-memory-source-v1'
ASSET_MEMORY_RECEIPT = 'optional-asset-memory.json'
ASSET_MEMORY_ACCEPTANCE = '12961c60268e6c199257f18ce1f52274905be02974079e064236d94744f00085'
ASSET_MEMORY_WITNESSES = {
    'primary': 'd8bd2c69eb58704a36aa4e1f0d8f2457bd56a91461abc827fdd407626dbb96d1',
    'light': '5bfd60b508c9fa0c30642e8f69486842d25af4b31028d7c8b78ff9a34ce8cba9',
}
ASSET_MEMORY_REVIEWED = {
    'primary': '56398313ec0f19fae04bda08abb1e221362c1c0bcbe74a430ba3da399d33578b',
    'light': 'c8eb45844bf6dc9959fad136ef372b2f9602654ffb9bacb6464a22ed5c715881',
}
CHATKIT_LIMIT_RECORD = 'q4t-profile-business-v133'
CHATKIT_LIMIT_FORMAT = 'q4t-chatkit-limit-retry-source-v1'
CHATKIT_LIMIT_RECEIPT = 'chatkit-budget-errors.json'
CHATKIT_LIMIT_ACCEPTANCE = '0c2d8f24fae7dabb5c1b9dbd26f7584eadd4049dcfa09e0e5b8d513a7fc47a3a'
CHATKIT_LIMIT_WITNESSES = {
    'primary': '52f9168953d07d10a9ac0322f9d3acab20925beb83e0be7e925499a462089d0c',
    'light': 'c6ec11bbe0bb7235ca5d6b70f34c2b1d6a6bcd1f21bd5271cd090af7fa0d000a',
}
CHATKIT_LIMIT_REVIEWED = {
    'primary': '0ea585dad92818ba0c7109bf153f69c65bcbf8f7c37c8f807871f473e020b20a',
    'light': 'cf3c7269600c758ccfaaa135f147102a421c46a84d058498cf1c7b2384d210ad',
}
CHATKIT_DELEGATION_RECORD = 'q4t-profile-business-v131'
CHATKIT_DELEGATION_FORMAT = 'q4t-chatkit-delegation-retry-source-v1'
CHATKIT_DELEGATION_RECEIPT = 'chatkit-delegation-retry.json'
CHATKIT_DELEGATION_ACCEPTANCE = '4f068201f7719d482e53aa0dba1bc12c9a56330d7a7b4753d123dda3627b6ff2'
CHATKIT_DELEGATION_WITNESSES = {
    'primary': '563e27edfc3fc9ab274ec7335ae52124437ec00ceab1030bfb99f6cdc1359edc',
    'light': '3e1c2d335945cd25a6d0ac70f481337eb08a23557c7b310c360c584fa8ab97f1',
}
CHATKIT_DELEGATION_REVIEWED = {
    'primary': '5aca2deefe17fbc107b96c20c2ed69cecde3e3283ed459ae4739589d4e1c3d73',
    'light': 'f6bec3a618934be41666264f55e6c844abc23669f63f4856a4bd216630616c03',
}
ASYNC_POOL_RECORD = 'q4t-profile-business-v130'
ASYNC_POOL_FORMAT = 'q4t-private-async-pool-source-v1'
ASYNC_POOL_RECEIPT = 'private-async-pool.json'
ASYNC_POOL_ACCEPTANCE = '5ba1e9d1910d00a57b713b376bc6c2f74fdfd67e6f4a8e765ecdb004c02113bc'
ASYNC_POOL_WITNESSES = {
    'primary': 'efd12e3807ca4db9789e46447eba52895e69c75e23fd05306c0f8ff84fb2dfb0',
    'light': 'e5e7558ed429140a2cfb09d38c31f04562be5d068e318c766285d5450e77d3f4',
}
ASYNC_POOL_REVIEWED = {
    'primary': 'edcce6140a2a83a4a8fb1ee31ac5821b5d3407256605b7a9484dd4731cb87a16',
    'light': '657e582f672060f06d0f26dbd832f24d5f9b4bb17705dcdd686a03416017018b',
}
MEDIAWIKI_RECORD = 'q4t-profile-business-v129'
MEDIAWIKI_FORMAT = 'q4t-web-mediawiki-source-v1'
MEDIAWIKI_RECEIPT = 'mediawiki-opensearch.json'
MEDIAWIKI_ACCEPTANCE = '6f350ab897305c90d374753df75a2bb07edc27f707786c2ae6f4d71f72318c96'
MEDIAWIKI_WITNESSES = {
    'primary': '79836b5f4579987bfa8ace9c85cfa5cdba6de728c5c2906330920bd55bc87894',
    'light': '487edd11d517429dc4263b8b07a5a9b432bb33f74e6bb51a5fe64e13c15bf18c',
}
MEDIAWIKI_REVIEWED = {
    'primary': '5e0e5fcf06e43ccd40b88d8ecf97b39fdb775b69251fe4a24e34a0515db69158',
    'light': '8b463646b4aa046c442e4d029127cfdc1675d0e8be035e161c204c22a59b3005',
}
CHATKIT_ADMISSION_RECORD = 'q4t-profile-business-v128'
CHATKIT_ADMISSION_FORMAT = 'q4t-chatkit-browser-request-source-v1'
CHATKIT_ADMISSION_RECEIPT = 'chatkit-browser-requests.json'
CHATKIT_ADMISSION_ACCEPTANCE = 'd07e581b8a4184971f769a1ff626c7d5beb3280e7f16f016d320c60904d95bbb'
CHATKIT_ADMISSION_WITNESSES = {
    'primary': 'dbde3c647277089038f9985376477d81a39e7cf68d0f3e12b58083387b1c68ca',
    'light': '53d1518034ff495b1fdf5d646aeb4867314b77cf94a09096713d0d15e25f78ea',
}
CHATKIT_ADMISSION_REVIEWED = {
    'primary': '33d0f3d7bd4fc15df4a9912bf580ed4c8066d240430ead83faf3cb0963f454ed',
    'light': '321ea2859176236d8a9ba07e337317c57bc8856a2f54fbf618360c18bc22ef5c',
}
CHATKIT_QUOTE_RECORD = 'q4t-profile-business-v127'
CHATKIT_QUOTE_FORMAT = 'q4t-chatkit-quoted-input-source-v1'
CHATKIT_QUOTE_RECEIPT = 'chatkit-quoted-input.json'
CHATKIT_QUOTE_ACCEPTANCE = '57b3da8be8c80a77e6b382439aa0a964dd4fa3ac05a988d2b51afae0dee2fa32'
CHATKIT_QUOTE_WITNESSES = {
    'primary': '5e906ab004c71aa4835de1648d4d3e9670a98d7d73452bc937904a06a68fc1d6',
    'light': '807a213349e32e3b8b177ae999664ab7d9f0d6685c6183c105621b8e90a4a3b4',
}
CHATKIT_QUOTE_REVIEWED = {
    'primary': 'c2e288aabafeca714cf4e05320125b5e237f5a3d91ab4106dad1c31ddb9b60bc',
    'light': '308ac9e1400ac4953e74a923b2c66c77f544e9c35f5a8afb5a971e7ea536ba46',
}
CHATKIT_SCHEMA_RECORD = 'q4t-profile-business-v126'
CHATKIT_SCHEMA_FORMAT = 'q4t-chatkit-output-schema-source-v1'
CHATKIT_SCHEMA_RECEIPT = 'chatkit-output-schema.json'
CHATKIT_SCHEMA_ACCEPTANCE = '7496584c6050d9cf627d0f96afe4fd33d09a64c7cf4dc60279ee7e641d1fb997'
CHATKIT_SCHEMA_REVIEWED = {
    'primary': '0df08655d09e2b999b592e31a6d0b4f2727d8ec1d05975afa9d19502dbd3e342',
    'light': 'cd0d190a94a1b761755f1a31ed4362c6063a948aaee4977912a1516c81acdfec',
}
CHATKIT_SCHEMA_WITNESSES = {
    'primary': 'e6442a2de143a414eb9d08c7319839a23da1ed50bfb01242eca4c91c9e135897',
    'light': 'b9b897658e8a4f09674c4b2262f8057db87e289d83136377663a0cb4204aea20',
}
WORKFLOW_PROGRAM_RECORD = 'q4t-profile-business-v125'
WORKFLOW_PROGRAM_FORMAT = 'q4t-registered-workflow-program-source-v1'
WORKFLOW_PROGRAM_RECEIPT = 'registered-workflow-program.json'
WORKFLOW_PROGRAM_ACCEPTANCE = 'b54ad9ff886885314d03e7c0a6288257d2e77b0dd9a3206b5b9bbce2498b4490'
WORKFLOW_PROGRAM_REVIEWED = {
    'primary': '847c1ac6cd83dad5ac458f1ce86c9a2eac34f7778476764a99b471f905afb90a',
    'light': 'eed49365eeb3aaf095ec1a242b14fe9f5f2ed612bb137f0fe4e55a7733034ef3',
}
WORKFLOW_PROGRAM_WITNESSES = {
    'primary': 'bdfb114dd0cce317d9cd575e652aee9a996fb91b7da6f16fd85dfa0603070679',
    'light': '18434251517168360194001458503f1209bd902cd24f371c7612f51454d89df6',
}
WORKFLOW_MCP_RECORD = 'q4t-profile-business-v124'
WORKFLOW_MCP_FORMAT = 'q4t-registered-workflow-mcp-source-v1'
WORKFLOW_MCP_RECEIPT = 'registered-workflow-mcp.json'
WORKFLOW_MCP_ACCEPTANCE = '206981ef3c4a9afc57902179fbe721f002d67bf878498d53dc1415d47a922e2e'
WORKFLOW_MCP_REVIEWED = {
    'primary': '224075f4511c7721cd77b22299182da944069b5f292f3b4eb9fbe3abfce2c00e',
    'light': '29323232ad0a067393207910f0bde0c35461b415f255d28688bd39b5a0abee44',
}
WORKFLOW_MCP_WITNESSES = {
    'primary': '3d42fe44cb2eb0c46ba43cded164d3c4b2b224989a46748959196c53ee853ceb',
    'light': 'e5cf30a233c87d917f21498c53d4c9627827f6a61b11eaaa426829b8acaa7e6a',
}
SPEECH_SELECTION_RECORD = 'q4t-profile-business-v123'
SPEECH_SELECTION_FORMAT = 'q4t-configured-speech-voices-source-v1'
SPEECH_SELECTION_RECEIPT = 'configured-speech-voices.json'
SPEECH_SELECTION_ACCEPTANCE = '02ad17638e20b91e1d06a5223f380d7fa0253adc96f5ccac6e65873f9ab3a5bc'
SPEECH_SELECTION_REVIEWED = {
    'primary': '7b47bb60dd673c269642a7fce8715927e83929c428d326aceaff09b6b8e995db',
    'light': '719a5bd4745628349da5b80718d6995f942da06aff971a98a7133b16a6d503be',
}
# Native TLS SDK exchanges, PCM, engine, ingress and shared GPU lease per role.
SPEECH_SELECTION_WITNESSES = {
    'primary': '9f614c9ba1761860f841834b8ade9bfd75d0a94e4db1e1cf3fe06bd0d7b1aa56',
    'light': '7e058482b65c76765c107873a86df280da2005baf0ae7c344d15336f949c8e49',
}
PROMPT_VOICE_RECORD = 'q4t-profile-business-v122'
PROMPT_VOICE_FORMAT = 'q4t-prompt-voice-source-v1'
PROMPT_VOICE_RECEIPT = 'prompt-voice-capacity.json'
PROMPT_VOICE_REVIEWED = {
    'primary': 'a3f36a79e09867feca49344d4695bb55459eba6fd12ec34a4c527474aa5fa802',
    'light': 'c5c14e6323fe9ff0ee1b608997689f5dd153f4cc1800f28601e420b1d8ea4c20',
}
# Canonical complete SDK, ownership, audio and lease witnesses from both
# authenticated service capacities in speech-weight-memory.json.
PROMPT_VOICE_WITNESSES = {
    'primary': '82cb0ef08c0e184b3972dcf4390b048f653addca9227e3055b3530034288d934',
    'light': 'bdaf8a79e5f0e64274035e2192ee69e367ab49a5b10d53fadddf5e36d675c409',
}
WEB_PREVIEW_RECORD = 'q4t-profile-business-v121'
WEB_PREVIEW_FORMAT = 'q4t-preview-search-source-v1'
WEB_PREVIEW_RECEIPT = 'preview-search-capacity.json'
WEB_PREVIEW_REVIEWED = {
    'primary': '5bc9d08e1dd0bad4f36884fac093597e31adc93db61c77ff1598967f5d197961',
    'light': '8b67e6657570f3bb26401ff21931e924e66458e605341fd8c8ed5e11ec7b7b0d',
}
MEDIA_DISCOVERY_RECORD = 'q4t-profile-business-v120'
MEDIA_DISCOVERY_FORMAT = 'q4t-media-discovery-source-v1'
MEDIA_DISCOVERY_RECEIPT = 'media-plugin-discovery.json'
MEDIA_DISCOVERY_REVIEWED = {
    'primary': '279d5c35f858d32a00d117b6a15ac0f31bdf859b6b0ce9ed7bec398b992030d0',
    'light': '5e50542b5642bbc7f21e4e02323eb9763b39b2925e05ed7a7e4e9e5b7e80177b',
}
OUTBOUND_SIP_RECORD = 'q4t-profile-business-v119'
OUTBOUND_SIP_FORMAT = 'q4t-outbound-sip-source-v1'
OUTBOUND_SIP_RECEIPT = 'outbound-sip-handoff.json'
OUTBOUND_SIP_CAPABILITY = dict(trunk='transport.trunk', scheme='sips', ring_timeout_seconds=180,
                               connected_timeout_seconds=7200)
OUTBOUND_SIP_REVIEWED = {
    'primary': '6342bb488d2493c11cce6346c2108c5e8747474701f5be14ce9e48d3a1535d74',
    'light': '928c282efbade1ba5a2a0b091656ff8b7110889734d76b4211b47ee5ffb89972',
}

TRANSCRIPTION_CREDENTIAL_RECORD = 'q4t-profile-business-v118'
TRANSCRIPTION_CREDENTIAL_FORMAT = 'q4t-transcription-credential-source-v1'
TRANSCRIPTION_CREDENTIAL_RECEIPT = 'realtime-transcription-handoff.json'
TRANSCRIPTION_CREDENTIAL_REVIEWED = {
    'primary': '78e9d23572d993034b90fd67c9d7a79dfdf3d66cce400508d6275c4de7fd32b5',
    'light': 'bd60688aa772a23be719b779a8c955832b79373f084408d60a43e7a132d38d31',
}

VECTOR_BATCH_RECORD = 'q4t-profile-business-v117'
VECTOR_BATCH_FORMAT = 'q4t-vector-batch-handoff-source-v1'
VECTOR_BATCH_RECEIPT = 'vector-batch-handoff.json'
VECTOR_BATCH_REVIEWED = {
    'primary': '52eb115247929b8c59fa7d4d712e02f15d07739e69c842841b966b5a8021a499',
    'light': '0975001587cbb6b89df2057103b1e6bfd1bb48849d3d4c7d747f0d9f7554b436',
}

HOSTED_SKILL_RECORD = 'q4t-profile-business-v116'
HOSTED_SKILL_FORMAT = 'q4t-hosted-skill-handoff-source-v1'
HOSTED_SKILL_RECEIPT = 'hosted-skill-handoff.json'
HOSTED_SKILL_REVIEWED = {
    'primary': '4d5b5f3bfe019e18162a8f668c9fe7bb2ecd9771ad8069132d85bed6d25a7782',
    'light': '70b914b89bce092510a28cd55f5bbbc6cb73f121c504f0e8df05ff62c0ba54ad',
}

VECTOR_FILE_HANDOFF_RECORD = 'q4t-profile-business-v115'
VECTOR_FILE_HANDOFF_FORMAT = 'q4t-vector-file-handoff-source-v1'
VECTOR_FILE_HANDOFF_RECEIPT = 'vector-file-handoff.json'
VECTOR_FILE_HANDOFF_REVIEWED = {
    'primary': 'e4e162290446719d670f64e8d57d3f291043ec91f481e660ad8b57c58654b874',
    'light': 'f2f5f53a15230b6d8d79e8fc8efdaa4154a317bf2aa812acb11332d54d4e1783',
}

VAULT_NAME_RECORD = 'q4t-profile-business-v114'
VAULT_NAME_FORMAT = 'q4t-vault-name-source-v1'
VAULT_NAME_RECEIPT = 'vault-name-handoff.json'
VAULT_NAME_REVIEWED = {
    'primary': 'ae08e76f421ede057707d20335b459f7e930e96d7fda5ca1956d68b679c29c1c',
    'light': 'a95ec197dd874b049435bf5569dbcced775cf83d40727a4109ea71a814b81506',
}

VAULT_METADATA_RECORD = 'q4t-profile-business-v113'
VAULT_METADATA_FORMAT = 'q4t-vault-metadata-source-v1'
VAULT_METADATA_RECEIPT = 'vault-metadata-handoff.json'
VAULT_METADATA_REVIEWED = {
    'primary': 'e707d5f6f319568441351dabe36c42ed75cb0a93a68a4313ad4494b85f7e44d7',
    'light': 'd11e2df74078ad2925914bdf23ed40e1f772864a49d1576d5990e633e95ecdfb',
}

METADATA_FILTER_RECORD = 'q4t-profile-business-v112'
METADATA_FILTER_FORMAT = 'q4t-metadata-filter-source-v1'
METADATA_FILTER_RECEIPT = 'metadata-filter-handoff.json'
METADATA_FILTER_REVIEWED = {
    'primary': '091112d135e034241113006933c20fb5747d82a0ca6abf4f87ceb34492db9729',
    'light': '316e6202e596addacab27cea3b4593b3a3360c14a99353124df80b66411d1958',
}

CHATKIT_TICKET_RECORD = 'q4t-profile-business-v111'
CHATKIT_TICKET_FORMAT = 'q4t-chatkit-managed-ticket-source-v1'
CHATKIT_TICKET_RECEIPT = 'chatkit-managed-ticket-handoff.json'
CHATKIT_TICKET_REVIEWED = {
    'primary': 'b0d1f3417391d29b1945f92477e9b42817a455adb0975045a663965b4ad199b6',
    'light': '68467020376d41221a251a7dd4b7e413b411c55172dc327a52d180a7abcc6990',
}

GRAPHICS_RECORD = 'q4t-profile-business-v110'
GRAPHICS_FORMAT = 'q4t-video-graphics-source-v1'
GRAPHICS_RECEIPT = 'video-graphics-handoff.json'
GRAPHICS_REVIEWED = {
    'primary': 'c7dff4b80ff168a19bf9b61cf207c10d6e35fc08078cfbef86be1d48198f0718',
    'light': 'bbe58f6a017b4c43bf4c2d1dd1b16c799d83d0a00e096a6d12c7d7a2fa5eaa93',
}

VECTOR_EXPIRATION_RECORD = 'q4t-profile-business-v109'
VECTOR_EXPIRATION_FORMAT = 'q4t-vector-expiration-source-v1'
VECTOR_EXPIRATION_RECEIPT = 'vector-store-expiration.json'
VECTOR_EXPIRATION_REVIEWED = {
    'primary': 'f8cd1da48dfbeb5f23d36dae47890027fbb0bc6ff25309ad030c111126ad6c58',
    'light': '6c6c8309db3a88edcaf0ee6698de110340ba9fc769d1175df055d54f6e0d8f57',
}
ENVIRONMENT_FILE_PAGE_RECORD = 'q4t-profile-business-v108'
ENVIRONMENT_FILE_PAGE_FORMAT = 'q4t-environment-file-page-source-v1'
ENVIRONMENT_FILE_PAGE_RECEIPT = 'environment-file-pages.json'
ENVIRONMENT_FILE_PAGE_REVIEWED = {
    'primary': 'ce9ab5230a13f4828ae14baba0faef5927be66eec1446e462816dd74932460f2',
    'light': 'c93d5965a7784b7ec46cfbdf923b5b2e1aca25f4309e7d846d3e3674b116e14d',
}
VOICE_DELETION_RECORD = 'q4t-profile-business-v107'
VOICE_DELETION_FORMAT = 'q4t-voice-deletion-source-v1'
VOICE_DELETION_RECEIPT = 'voice-deletion.json'
VOICE_DELETION_REVIEWED = {
    'primary': '7a999d7fe9081514139d1472c54e6b6858133dc55192cab604c88c7c34b88e3e',
    'light': '138775424e53d000a14bbaf606b8fe73d261cc833d2c8cb7b92aa362d3b97d3f',
}
VECTOR_INGESTION_RECORD = 'q4t-profile-business-v106'
VECTOR_INGESTION_FORMAT = 'q4t-vector-ingestion-outcomes-source-v1'
VECTOR_INGESTION_RECEIPT = 'vector-ingestion-outcomes.json'
VECTOR_INGESTION_REVIEWED = {
    'primary': 'd03406afdb3a6ea3f326b9b5e07b9fdfff2d1bd852eb88cbc91d0878a762aa18',
    'light': '0b12978ebe24a7d265ab2d4b4ac447f4eaf47a260a61cb4a3a8f5709e6365290',
}
STORE_VIEWS_RECORD = 'q4t-profile-business-v105'
STORE_VIEWS_FORMAT = 'q4t-vector-store-views-source-v1'
STORE_VIEWS_RECEIPT = 'vector-store-views.json'
STORE_VIEWS_REVIEWED = {
    'primary': 'ad5f17ca368cfe03b5cb3b7d5dd9aee393383d2de6ba6aea3f444972d12c1ef3',
    'light': '71ea1b4b877698aba1cd6d8a4d0fc3f7eb45cae068b54dd4066d3a59d11cd839',
}
COMPLETION_LIMIT_RECORD = 'q4t-profile-business-v104'
COMPLETION_LIMIT_FORMAT = 'q4t-completion-candidate-limit-source-v1'
COMPLETION_LIMIT_RECEIPT = 'completion-candidate-limit.json'
COMPLETION_LIMIT_REVIEWED = {
    'primary': 'cc6c8ae39a35b95b579a4cca0d51f6b3cf64e7b2ed6da3da6668975387c08e06',
    'light': 'f328e66696cf7fe43b9ea793093b16f48440fb32982a9b35254004c8a6e2fe26',
}
PROJECTION_RECORD = 'q4t-profile-business-v103'
PROJECTION_FORMAT = 'q4t-responses-include-projection-source-v1'
PROJECTION_RECEIPT = 'responses-include-projection.json'
PROJECTION_REVIEWED = {
    'primary': '31fbe427aba04806de3fbba73d1791fa978971abcd9673eb5f3ff5afb55659a1',
    'light': '42cd56e78f9a7128c4a77ba3e3a8e6f510896eacf09f4e317f5cc95d2b7e94d6',
}
PRODUCER_RECORD = 'q4t-profile-business-v102'
PRODUCER_FORMAT = 'q4t-responses-producer-source-v1'
PRODUCER_RECEIPT = 'responses-producer-handoff.json'
PRODUCER_REVIEWED = {
    'primary': '2aff60937a1f930e7f825cddf32f2a4a2fa1e2d9cee3764829e9394237c1a1f1',
    'light': '8e4b624d76b8be197dc2d7e2044f9e2cd19b92339f72bdda60125f82bc00c37e',
}
OVERLAP_DISCOVERY_RECORD = 'q4t-profile-business-v101'
OVERLAP_DISCOVERY_FORMAT = 'q4t-overlap-transcription-source-v1'
OVERLAP_DISCOVERY_RECEIPT = 'overlap-transcription-handoff.json'
OVERLAP_DISCOVERY_REVIEWED = {
    'primary': '251f4fa11724a614834663421b527250ca83133a73668d2927b23d1f589c1d3d',
    'light': 'c696545ba4385e64e9d921a6cda15d9d7f3bbecb9a53f90f9309f1e66c4fdfbf',
}
STREAM_TEXT_RECORD = 'q4t-profile-business-v100'
STREAM_TEXT_FORMAT = 'q4t-stream-text-source-v1'
STREAM_TEXT_RECEIPT = 'responses-stream-text-handoff.json'
STREAM_TEXT_REVIEWED = {
    'primary': '6c2a27d94d194293ea4b612e2359b520d86c4045e4aa18b35481fbd11553268f',
    'light': '3bc537a542d56187161ebe46134d260b670b01b9c24dca1ad1e07c96ab31ba3c',
}
WEB_PROVIDER_RECORD = 'q4t-profile-business-v99'
WEB_PROVIDER_FORMAT = 'q4t-web-provider-source-v1'
WEB_PROVIDER_RECEIPT = 'web-provider-handoff.json'
WEB_PROVIDER_REVIEWED = {
    'primary': 'be03127c972efae4ee666236090934e5e836209e2c2502f0309eb7412928244c',
    'light': 'aa460d395a3312fe0d366adc7d04c6c73d851fc28e388c764f9c2d3030cfb040',
}
BATCH_CANCEL_RECORD = 'q4t-profile-business-v98'
BATCH_CANCEL_FORMAT = 'q4t-batch-cancellation-source-v1'
BATCH_CANCEL_RECEIPT = 'batch-cancellation-handoff.json'
BATCH_CANCEL_REVIEWED = {
    'primary': '3b1d159b0fb555417152c68ff4c3cb24fb6b58d70746b609fd03ed53f91d992c',
    'light': 'eb19d5709fb8779f65143688c0e5b1362b31e3bc2bae1a69d0d9f46c50ba38d7',
}
DIAGNOSTIC_OUTPUT_RECORD = 'q4t-profile-business-v97'
DIAGNOSTIC_OUTPUT_FORMAT = 'q4t-serve-diagnostic-output-v1'
DIAGNOSTIC_OUTPUT_RECEIPT = 'serve-diagnostic-output.json'
DIAGNOSTIC_OUTPUT_REVIEWED = {
    'primary': '5a5879ea1de47cf1305740fb77325db186fea07f4ee128cb22c610f20843260d',
    'light': 'cad2a869b6c8dd5f0ff443ae861088a285e62129f269d2c966a789f27fb2fbe7',
}
UPLOAD_COMPLETION_RECORD = 'q4t-profile-business-v96'
UPLOAD_COMPLETION_FORMAT = 'q4t-upload-completion-source-v1'
UPLOAD_COMPLETION_RECEIPT = 'upload-completion-handoff.json'
UPLOAD_COMPLETION_REVIEWED = {
    'primary': '18b2a024dca4a3c3751a2df87bc0f4e0ee707d9c5fd70cfb36bd66c97dfd447c',
    'light': '72086a2220762afafd6f9d4312b02c66ec75469001e27e5015409be3ce71e9ad',
}
PENDING_BROWSER_RECORD = 'q4t-profile-business-v95'
PENDING_BROWSER_FORMAT = 'q4t-pending-browser-source-v1'
PENDING_BROWSER_RECEIPT = 'chatkit-pending-handoff.json'
PENDING_BROWSER_REVIEWED = {
    'primary': '3780b4370b2b8f07fb51ff250e2594e9c65a046769902502af16bb60da792cf5',
    'light': '20e124dab45dc4f5ad93303765ea9b6f390a1192ba60109f002b573593fad7e8',
}
ASSET_RETRIEVAL_RECORD = 'q4t-profile-business-v94'
ASSET_RETRIEVAL_FORMAT = 'q4t-asset-retrieval-source-v1'
ASSET_RETRIEVAL_RECEIPT = 'asset-retrieval.json'
ASSET_RETRIEVAL_REVIEWED = {
    'primary': '7b04a80f2e775df65d83a6859d2cb8c26a33df9080cd4bebb07d0108aaed33ee',
    'light': 'ba466cda9a00d8d65d640eb276b931ed75078cf07d4df6a048a28a0acdcb3763',
}
CURSOR_PAGE_RECORD = 'q4t-profile-business-v93'
CURSOR_PAGE_FORMAT = 'q4t-cursor-page-source-v1'
CURSOR_PAGE_RECEIPT = 'cursor-page-handoff.json'
CURSOR_PAGE_REVIEWED = {
    'primary': 'c1def8b895002cdbc2ab311ba5bad941492006395afe18724fb6ec96c32a0cb6',
    'light': '4d25ea57ea19d407789b7425f4a2b3b3d10327a6cf2138cf786089674343bfd5',
}
AGENT_TURN_CACHE_RECORD = 'q4t-profile-business-v92'
AGENT_TURN_CACHE_FORMAT = 'q4t-agent-turn-cache-source-v1'
AGENT_TURN_CACHE_RECEIPT = 'agent-turn-cache-handoff.json'
AGENT_TURN_CACHE_REVIEWED = {
    'primary': '1298d1297790336b247722629ae0059a0b7698e70ccad04105f4ed325bcda672',
    'light': '8c6c08fcac482f0e80795535cc7ea759ed4a12c17c67a6af0cef346ad8b87a7f',
}
RECORDING_DOWNLOAD_RECORD = 'q4t-profile-business-v91'
RECORDING_DOWNLOAD_FORMAT = 'q4t-recording-download-source-v1'
RECORDING_DOWNLOAD_RECEIPT = 'recording-device.json'
RECORDING_DOWNLOAD_REVIEWED = {
    'primary': '0278cb6882073a5c61731adc36aa8fadd8702ccf0d8d8309f901b50b7abced45',
    'light': '885d7d04f17678fd52b2dfd055ccd91aba3de36d6820f5c9d84f740a805a33ce',
}
NODE_SDK_RECORD = 'q4t-profile-business-v90'
NODE_SDK_FORMAT = 'q4t-node-sdk-reader-source-v1'
NODE_SDK_RECEIPT = 'node-sdk-reader-handoff.json'
NODE_SDK_REVIEWED = {
    'primary': 'a2705073e91a2ba9c217f67369c14145a301c1e21e5a68f04df73691fe695d6e',
    'light': '82f4f873f3f90db5d7853e4bfb8c1c3eaf9e987a28bb7ff98c01b4eecb68592d',
}

PROGRAM_SDK_RECORD = 'q4t-profile-business-v89'
PROGRAM_SDK_FORMAT = 'q4t-program-sdk-reader-source-v1'
PROGRAM_SDK_RECEIPT = 'program-sdk-reader-handoff.json'
PROGRAM_SDK_REVIEWED = {
    'primary': 'f28848bd6c06fe5aed1cda3f4b55f775e51f231c8f4cd6191872da76891e1cc8',
    'light': 'c0ca345b2002585807d53138337787349e43ed96bc7062277bf00a59c7bd7cf4',
}

COMPACT_MEDIA_RECORD = 'q4t-profile-business-v88'
COMPACT_MEDIA_FORMAT = 'q4t-compact-media-source-v1'
COMPACT_MEDIA_RECEIPT = 'compact-media-handoff.json'
COMPACT_MEDIA_REVIEWED = {
    'primary': 'd6cf6b10cf20fd9af51ebd45ff001a906ad9165a47528ca197bfd27c9d75b00a',
    'light': '4bb3af7504572a94678dd33869f18ad3d88116f9c4f8614b1dbf27ed629fbc91',
}

COMPACT_WINDOW_RECORD = 'q4t-profile-business-v87'
COMPACT_WINDOW_FORMAT = 'q4t-compact-window-source-v1'
COMPACT_WINDOW_RECEIPT = 'compact-window-handoff.json'
COMPACT_WINDOW_REVIEWED = {
    'primary': '3cc6f3e21fe4bc56e789c1dba8c4aee5854a9a275240e4a7acece3033f52b1b1',
    'light': 'b9ede4efceb00ccf7cbd46673cf75e00cb9acbbbf9db5d8969847a810fecf756',
}

MCP_ERROR_RECORD = 'q4t-profile-business-v86'
MCP_ERROR_FORMAT = 'q4t-mcp-error-reader-source-v1'
MCP_ERROR_RECEIPT = 'mcp-error-reader-handoff.json'
MCP_ERROR_REVIEWED = {
    'primary': '23a7dbe063d502452028b6c5c031ce46e1e478aab22b4ffac74361920907204e',
    'light': '0e2f5f1946f086ae4c468f21d3b3882b6ce5d1c1508eff1cb6153514b92260d4',
}

CACHE_RETENTION_RECORD = 'q4t-profile-business-v85'
CACHE_RETENTION_FORMAT = 'q4t-response-cache-retention-source-v1'
CACHE_RETENTION_RECEIPT = 'response-cache-retention-handoff.json'
CACHE_RETENTION_REVIEWED = {
    'primary': '56b9fc32ecd98a3678cd6d54c6efbf37b6ff355a1c5da7df65d102d23e42d767',
    'light': '8c44ff6c8bfe6ba6d84b0bbf123171f6c140e0ef7dd132d3716f7394c4ee6d53',
}

LAYER_RECORD = 'q4t-profile-business-v84'
LAYER_FORMAT = 'q4t-video-layer-source-v1'
LAYER_RECEIPT = 'video-layer-handoff.json'
LAYER_REVIEWED = {
    'primary': '7ff3cd08a248bd5b994142a9eaae14d61c6150bdece24af490dd44cdc60a6c09',
    'light': '4c627cddf1b60b1e131ca632e9a5645af8b93c01b8ffcf8ea5c3f621428d3877',
}

INTERRUPTED_RETRY_RECORD = 'q4t-profile-business-v83'
INTERRUPTED_RETRY_FORMAT = 'q4t-chatkit-interrupted-retry-source-v1'
INTERRUPTED_RETRY_RECEIPT = 'chatkit-interrupted-retry-handoff.json'
INTERRUPTED_RETRY_REVIEWED = {
    'primary': 'd383563ac564202a5290b5e7bc8d101b9dfa12faf6160d3ce26ac228ea79de49',
    'light': 'bfd253d23bfaa0904d809b7e27c581b3476d3368c9839cdeb7cfe159fa7a7851',
}

GRID_RECORD = 'q4t-profile-business-v82'
GRID_FORMAT = 'q4t-video-track-grid-source-v1'
GRID_RECEIPT = 'video-track-grid-handoff.json'
GRID_REVIEWED = {
    'primary': 'c5aa3df34136466d52e8b2c9c4d59950cc74ba584ad152938fb761596db1de03',
    'light': 'b5ee96a9a4deb6a783661eaecf75cfdb3f4cca962408c73ced1fe94a66878786',
}

FORK_RECORD = 'q4t-profile-business-v81'
FORK_FORMAT = 'q4t-program-fork-source-v1'
FORK_RECEIPT = 'program-fork-handoff.json'
FORK_REVIEWED = {
    'primary': '9d1040ded9d883e8e7ea34836bd3f6f45dfc4bb9ee541d7346c2678862c76910',
    'light': 'a9730796f469417ed76b068f67b07ee28aa1290c1f412f746d249fbbd3c03637',
}

CLIENT_SHELL_RECORD = 'q4t-profile-business-v80'
CLIENT_SHELL_FORMAT = 'q4t-client-shell-source-v1'
CLIENT_SHELL_RECEIPT = 'client-shell-handoff.json'
CLIENT_SHELL_REVIEWED = {
    'primary': 'a7c560d2d82131d5c12af7fa9a10596c1fe14c27a4f535c27854d8f41ca6b72a',
    'light': '89c6d8e36fd13e8a99b0e228672e88d72a32a89f744a034f0ee6a3b9f2234124',
}

PATCH_RECORD = 'q4t-profile-business-v79'
PATCH_FORMAT = 'q4t-client-patch-source-v1'
PATCH_RECEIPT = 'client-patch-handoff.json'
PATCH_REVIEWED = {
    'primary': '0c2594edafea9df9943d219a8b3ddf093f1298cebbc048c7e6b5966ea372eb2b',
    'light': '7e9975255a9f3695feca9cc2256eb0c0b38190ea128bd3e040702adfb6734d2b',
}

LOCAL_SHELL_RECORD = 'q4t-profile-business-v78'
LOCAL_SHELL_FORMAT = 'q4t-local-shell-source-v1'
LOCAL_SHELL_RECEIPT = 'local-shell-handoff.json'
LOCAL_SHELL_REVIEWED = {
    'primary': 'c07ac86d9a8ee13907f8fa2543a20e431363dd97e85c1ee3426608ac5aa2c1d2',
    'light': '6d7e4ab4489bb12efbc3979b8799d9b7684c13631a4fdbe33bfb60b223427bde',
}

APPROVAL_IDS_RECORD = 'q4t-profile-business-v77'
APPROVAL_IDS_FORMAT = 'q4t-approval-identifiers-source-v1'
APPROVAL_IDS_RECEIPT = 'approval-identifiers-handoff.json'
APPROVAL_IDS_REVIEWED = {
    'primary': 'b876117bd4ae572690faa04d5beaada2224388f74eba64d87ca73f2f555fe09b',
    'light': '7d9e387e7da63b792710a06bd0b43cc2c71e26f15e630bdad21014bb80bb3a11',
}

COMPACT_RECORD = 'q4t-profile-business-v76'
COMPACT_FORMAT = 'q4t-conversation-compaction-source-v1'
COMPACT_RECEIPT = 'conversation-compaction-handoff.json'
COMPACT_REVIEWED = {
    'primary': '01456f89abc4efe5ba8d3b500d6e62a86967f231e17312cb3a9dba7c33535af8',
    'light': 'bfa36caadd7e7b075d41d2addaacd06c816d82b94797ae35481b9a4857dc8b34',
}

PARTS_RECORD = 'q4t-profile-business-v75'
PARTS_FORMAT = 'q4t-stored-content-parts-source-v1'
PARTS_RECEIPT = 'stored-content-parts-handoff.json'
PARTS_REVIEWED = {
    'primary': '61b4bdfc5885171b7138eed9e071d8a40d421959f7f038362852689ead3249a5',
    'light': '955eb53527942fde0b6aed319c1f86a80a7c658d846c5b9186fde097afec497e',
}

NULL_HISTORY_RECORD = 'q4t-profile-business-v74'
NULL_HISTORY_FORMAT = 'q4t-null-assistant-history-source-v1'
NULL_HISTORY_RECEIPT = 'null-assistant-history-handoff.json'
NULL_HISTORY_REVIEWED = {
    'primary': 'cdc43682c65e2d905cbfef6fb3f5f9f146812bf978db4219f91f6d4e21401d3a',
    'light': 'f83427f21c79690bc278413a1def13d054b7196488dc0ec559c4300efbf14083',
}

TOOL_MAP_RECORD = 'q4t-profile-business-v73'
TOOL_MAP_FORMAT = 'q4t-tool-map-source-v1'
TOOL_MAP_RECEIPT = 'tool-map-handoff.json'
TOOL_MAP_REVIEWED = {
    'primary': '91353897f1b88dd4916281832177ed7ee542ef1a8e6c81a25578b7241f8c149a',
    'light': '3f4f1574bd3d077409bd418a6d50ba49fa0b60619962f3cc82962ddaedbd3bf5',
}

REGION_RECORD = 'q4t-profile-business-v72'
REGION_FORMAT = 'q4t-quickdraw-region-source-v1'
REGION_RECEIPT = 'quickdraw-region-handoff.json'
REGION_REVIEWED = {
    'primary': '39a046137baf97478e5f9b26505ba965671eefc4e73416479e53055d9b91c61a',
    'light': 'fcc7d3e93d1c3371e7916e9c27a6a22d41019c1865a3bffd3336ac91306c1b25',
}

VIDEO_CLIP_RECORD = 'q4t-profile-business-v71'
VIDEO_CLIP_FORMAT = 'q4t-video-clip-source-v1'
VIDEO_CLIP_RECEIPT = 'video-clip-handoff.json'
VIDEO_CLIP_REVIEWED = {
    'primary': 'a01b774721c1b207b148a3704fd5b7c7bda25c8d05ec60dc2205b3602015f4fa',
    'light': '96d044ff214120db59b9dc5f7151f1375035492333f7728ef8e486851e8b80b0',
}
CLIP_CAPABILITY = dict(track_grid='whole-pixel', source='quicktime-movie-and-track',
                       exterior='black', frozen_conversion='q4t.cpu_video_png.v6')

RESPONSE_FAILURE_RECORD = 'q4t-profile-business-v70'
RESPONSE_FAILURE_FORMAT = 'q4t-response-failure-source-v1'
RESPONSE_FAILURE_RECEIPT = 'response-failure-handoff.json'
RESPONSE_FAILURE_REVIEWED = {
    'primary': '9396f0b67a256784879cd37957a835591f1ec6d5e7a01427563f08f662f30dc7',
    'light': '6aee1dbf9a8f9544b348302f16144cabf5790a1f745b05633735194a5a4c9392',
}

EVAL_CANCEL_RECORD = 'q4t-profile-business-v69'
EVAL_CANCEL_FORMAT = 'q4t-eval-cancel-source-v1'
EVAL_CANCEL_RECEIPT = 'eval-cancel-handoff.json'
EVAL_CANCEL_REVIEWED = {
    'primary': 'b21b02f1f089fc337db9c373ba1066e9464785a89c768fb38f75dd267d639ba0',
    'light': '9053cbc75155ea539fbb4896f1daa974248157204e440fd95c2b0baae96d7ad5',
}

FRAME_RECORD = 'q4t-profile-business-v68'
FRAME_FORMAT = 'q4t-visual-frame-source-v1'
FRAME_RECEIPT = 'visual-frame-handoff.json'
FRAME_REVIEWED = {
    'primary': '53733256f15b3801f7d5b1713d532b940e3a5db318621607226b4c94944246da',
    'light': 'ae46ec08ec7cd100300781c098f96fe446cabad890d6b37203d22dc9a9032e49',
}

VISUAL_ANSWER_RECORD = 'q4t-profile-business-v67'
VISUAL_ANSWER_FORMAT = 'q4t-visual-answer-source-v1'
VISUAL_ANSWER_RECEIPT = 'visual-answer-handoff.json'
VISUAL_ANSWER_REVIEWED = {
    'primary': '59d8f260fb2d4f987220e19f9ae46c141ce8f9ddce6817575eed296465d5dc01',
    'light': '297d0c4e991ac54189ae2eaca2a09626c4f092ca7ad974dd53e023d5fce4b51a',
}

MEDIA_HANDOFF_RECORD = 'q4t-profile-business-v66'
MEDIA_HANDOFF_FORMAT = 'q4t-response-media-source-v1'
MEDIA_HANDOFF_RECEIPT = 'response-media-handoff.json'
MEDIA_HANDOFF_REVIEWED = {
    'primary': '48771b76e80864cb381a912c193891baacd24250d2a2498bab2c05bd72c82700',
    'light': '81c9607df693cb15f854d4909bc9392801bee4269b4880d8d16f12d8f1d3c1b5',
}

SESSION_CONTROL_RECORD = 'q4t-profile-business-v65'
SESSION_CONTROL_FORMAT = 'q4t-agent-session-control-source-v1'
SESSION_CONTROL_RECEIPT = 'agent-session-control-handoff.json'
SESSION_CONTROL_PILOT_REVIEWED = {
    'primary': 'c19e8f803424de7b8f595afc4d8c67a172b79708ef9ec9b0a3efd900512c5fe8',
    'light': '786810a13ebf613cbca5027f05a3e6c1265f8ee238a35734b203aa364d45fbc2',
}

SESSION_CONTROL_RECOVERY_REVIEWED = {
    'primary': 'c08b3f86473596fbc84bb1a12faa802bdc27f7476e0cee11a6e0cc4cffee7e07',
    'light': 'eb90580a6d0b0a7068ac53b94c2ae0efb0dfa51949ef95796a8106f9112ee998',
}

SESSION_CONTROL_REVIEWED = {
    'primary': '68f7313537f01bae223b8735e4d7514753a743acd4b259b94ccc12e350549ce4',
    'light': '5f92707475a6a04a32ccc13d3b9eeb64cf8eef141c545fa375749fd03c54adc2',
}

CHATKIT_WIDGET_RECORD = 'q4t-profile-business-v64'
CHATKIT_WIDGET_FORMAT = 'q4t-chatkit-widget-source-v1'
CHATKIT_WIDGET_RECEIPT = 'chatkit-widget-handoff.json'
CHATKIT_WIDGET_REVIEWED = {
    'primary': 'a4fe7f963ef2c7735699f03e2a56c756e53d534f3fb7f113aa02cc318cd7491a',
    'light': 'cbd157c6529affc3563089ac7861dbfa6fca647b48ac7d50f9bc0562fe621924',
}
CHATKIT_IMAGE_RECORD = 'q4t-profile-business-v63'
CHATKIT_IMAGE_FORMAT = 'q4t-chatkit-image-source-v1'
CHATKIT_IMAGE_RECEIPT = 'chatkit-image-handoff.json'
CHATKIT_IMAGE_REVIEWED = {
    'primary': '5bf8d9d0665c87064807973f340efdb2b451b3a7b62875bc8d341f1685cdb19d',
    'light': '74a820ae18b2231ea817fe7c1307a2f6db685f4e87e8d0919d73e68b9b20746a',
}
CHATKIT_WORKFLOW_RECORD = 'q4t-profile-business-v62'
CHATKIT_WORKFLOW_FORMAT = 'q4t-chatkit-workflow-source-v1'
CHATKIT_WORKFLOW_RECEIPT = 'chatkit-workflow-handoff.json'
CHATKIT_WORKFLOW_REVIEWED = {
    'primary': 'e7b73f093b01a9b74b97cad1417eb2df133ed447d4ee8c6b85e2f1a0af64e958',
    'light': '094242eb2be6752860004eb78f4442e4f0aa3dc45754c5fc55c5ac00b6810375',
}
CHATKIT_GENERATION_RECORD = 'q4t-profile-business-v61'
CHATKIT_GENERATION_FORMAT = 'q4t-chatkit-generation-source-v1'
CHATKIT_GENERATION_RECEIPT = 'chatkit-generation-handoff.json'
CHATKIT_GENERATION_REVIEWED = {
    'primary': '858b8111be51b5378b5f16082843dad6d2abbdf56e3366bee1d7f64a82b19ea4',
    'light': 'b79a92d5003ddb295b50c00849425eccfc55c5674c0554550d89b64ac7bde609',
}
CHATKIT_BROWSER_RECORD = 'q4t-profile-business-v60'
CHATKIT_BROWSER_FORMAT = 'q4t-chatkit-browser-output-source-v1'
CHATKIT_BROWSER_RECEIPT = 'chatkit-browser-output-handoff.json'
CHATKIT_BROWSER_REVIEWED = {
    'primary': 'acdcd284eb75f69e9dc7f0b85e75d4146edf049868b367e7935be4703d2fa34b',
    'light': 'ce580aca9e8f74bba813d7bc9bec97e2668278c54564db66d47601e84c4b5933',
}
CHATKIT_ACTIONS_RECORD = 'q4t-profile-business-v59'
CHATKIT_ACTIONS_FORMAT = 'q4t-chatkit-actions-source-v1'
CHATKIT_ACTIONS_RECEIPT = 'chatkit-actions-handoff.json'
CHATKIT_ACTIONS_REVIEWED = {
    'primary': '634261efdd85893eb3c778c59f7648e1f897b222826c871a30b3278a5bafdabc',
    'light': '95156e11971866c4e86909838931857929931f6a94bc4638d3cc3f1869626892',
}
CHATKIT_RETRY_RECORD = 'q4t-profile-business-v58'
CHATKIT_RETRY_FORMAT = 'q4t-chatkit-retry-source-v1'
CHATKIT_RETRY_RECEIPT = 'chatkit-retry-handoff.json'
CHATKIT_RETRY_REVIEWED = {
    'primary': 'd12779c9764a3fd17a59a01c62cbf05b967fe43aa0dd58dbfec6197d0932d805',
    'light': '9850ef16382e3717158652263f8e1867976c4e347684e1b577b799f22129a9e7',
}
STORED_REFUSAL_RECORD = 'q4t-profile-business-v57'
STORED_REFUSAL_FORMAT = 'q4t-stored-refusal-source-v1'
STORED_REFUSAL_RECEIPT = 'stored-refusal-handoff.json'
STORED_REFUSAL_REVIEWED = {
    'primary': '111af0f29262039f80b38f93f3dec904f0245f22655f827f96eb3cccd7d2775a',
    'light': 'dc83d48ae79f951b0b3c9ebdf957f7e6c29459b2eda52c97adb397286e4f6961',
}
TYPED_HISTORY_RECORD = 'q4t-profile-business-v56'
TYPED_HISTORY_FORMAT = 'q4t-typed-function-history-source-v1'
TYPED_HISTORY_RECEIPT = 'typed-history-handoff.json'
TYPED_HISTORY_REVIEWED = {
    'primary': 'a20dcaffedf0867ddbf7a0db9ab85fc96a9a626dfd61f1d7716b31f21272b057',
    'light': 'aaf1cffc4688eac8ecfb65185606db573ee85b49e55507ec245fa5756aa931ad',
}
TRACK_RECORD = 'q4t-profile-business-v55'
TRACK_FORMAT = 'q4t-video-track-source-v1'
TRACK_RECEIPT = 'alternate-track-handoff.json'
TRACK_REVIEWED = {
    'primary': 'f8c40e77e4eb07b40db75cbb2dc6c7a335a890eba18edd9872f5e0bea72147e8',
    'light': '0f5f5681a84f223721d9c64aaab1276fcf10f293c04dbf078a97254fb3a4fbc1',
}
CHARACTER_RECORD = 'q4t-profile-business-v54'
CHARACTER_FORMAT = 'q4t-video-character-source-v1'
CHARACTER_RECEIPT = 'video-character-handoff.json'
CHARACTER_REVIEWED = {
    'primary': '0383b5f9b4029b4df1d5f2d17d1d605c213cfb8e025fd55d9a309c16cf82c9de',
    'light': 'd86869c161d3c401ed6a70278644983d9dba262439b2842d45fec11154f03518',
}
CHARACTER_CAPABILITY = dict(endpoint='/v1/videos/characters', operations=['create', 'retrieve'],
                            scope='authenticated_client', source='original_encoded_clip',
                            max_name_characters=80, max_source_bytes=32 << 20, decoder_compiled=True)
COMPOSER_RECORD = 'q4t-profile-business-v53'
COMPOSER_FORMAT = 'q4t-chatkit-dictation-source-v1'
COMPOSER_RECEIPT = 'chatkit-dictation-handoff.json'
COMPOSER_REVIEWED = {
    'primary': 'a2a84dafd898a1ed1c8bae6cb6cd6333ff0a5dc6cb7f689befc106a604b36c10',
    'light': 'e3f170a3f64539e75ce3902f37f05d07f47cdc54fdebfcd3ed4492b4c8f6dbc9',
}
PAGINATION_RECORD = 'q4t-profile-business-v52'
PAGINATION_FORMAT = 'q4t-assistant-pagination-source-v1'
PAGINATION_RECEIPT = 'assistant-pagination-handoff.json'
PAGINATION_REVIEWED = {
    'primary': '10c882afa094a33b3608843a03eb90eb4a366c8f9b20d9100ed110f67b38e203',
    'light': '2820381c6a1cc285b5df2c1bfe6aafaee42b3caf06092877c4b43d23d8c2673e',
}
UPLOAD_RECORD = 'q4t-profile-business-v51'
UPLOAD_FORMAT = 'q4t-chatkit-upload-source-v1'
UPLOAD_REVIEWED = {
    'primary': 'ba60a7d3382d53de343add8600da9e35b71165744f946b8fed89e3ad1a1c9ead',
    'light': '24d393e5ae0b296c417dabc6e321cf81eb2fdfbb2f1d5d41c7f0ff9373b42876',
}
FEEDBACK_RECORD = 'q4t-profile-business-v50'
FEEDBACK_FORMAT = 'q4t-chatkit-feedback-source-v1'
FEEDBACK_REVIEWED = {
    'primary': 'b669f8e7ca99498b93481f15aab01544a42f8779ae81abf77cf3d10d0683953a',
    'light': 'b8c53412e568c6a9e8cd60914c2a5050114310f0118ddfd5d6ebfa8f5e11b82f',
}
METEOR_RECORD = 'q4t-profile-business-v49'
METEOR_FORMAT = 'q4t-eval-meteor-source-v1'
METEOR_REVIEWED = {
    'primary': 'd6c855feb1a35f78850a47153d5f619bf85fa9d390a14de9ab3682f78c20d658',
    'light': '79cb68f51944eeca14ca6c5b30e39ab97ec7851d06f33141827b3377951dc965',
}
HISTORY_RECORD = 'q4t-profile-business-v48'
HISTORY_FORMAT = 'q4t-historical-arguments-source-v1'
HISTORY_REVIEWED = {
    'primary': '953bcf79d1190b8e7e138ffbd146ebed89d58a472ad792fcfd099717bdce772c',
    'light': '8480702068d8d07cc56c9ce3a9560ebf3b5725e5e585d53ad71c7134fd43888f',
}
ISSUED_TOOL_HISTORY = dict(identified_results='complete_unique_batch',
    unordered_text_results=True, unordered_media_results=False,
    legacy_without_ids=True, legacy_shape_validation=True,
    arguments='required_object_or_json_object_text',
    result_content='required_string_or_array')
REPAIRED_TOOL_HISTORY = dict(ISSUED_TOOL_HISTORY,
    arguments='object_or_original_identified_argument_text',
    unidentified_arguments=ISSUED_TOOL_HISTORY['arguments'],
    non_mapping_text='quoted_assistant_history')
SAFETY_RECORD = 'q4t-profile-business-v47'
SAFETY_FORMAT = 'q4t-project-safety-source-v1'
SAFETY_CAPABILITY = dict(alerts=True, cases=True, publication='local_operator')
SAFETY_REVIEWED = {
    'primary': '94074d22b03e8ae3a0a61fac422291c0f229b348bce63a737f6ad56f80ccd1c8',
    'light': 'edfd08a8083ef3e4a435bef3b9d415ad8ed57be3e7112981083444b13061a70a',
}
COSINE_RECORD = 'q4t-profile-business-v46'
COSINE_FORMAT = 'q4t-eval-cosine-source-v1'
COSINE_REVIEWED = {
    'primary': '3a06296e569444482724f6b6415e19d61512f6ccdb5dae66a957e667ff330e92',
    'light': '0809999642ccd316c363a0a969ab045aeaf3c006594c7b22517cc4b9218c69af',
}
EVAL_RECORD = 'q4t-profile-business-v45'
EVAL_FORMAT = 'q4t-eval-source-v1'
EVAL_REVIEWED = {
    'primary': 'bd258166e4b8719408474b18aac3a5cf684722753f1bfc7e75709d53097cfe8e',
    'light': 'f8d8c92cab7612628fb1c105afdea20a9c081b77289e6a745367aded9db4a95b',
}
EVAL_CAPABILITY = dict(endpoint='/v1/evals',
    run_sources=['jsonl', 'completions', 'responses'],
    stored_sources=['stored_completions', 'responses'],
    graders=['string_check', 'text_similarity', 'python', 'label_model', 'score_model'],
    text_similarity=['fuzzy_match', 'bleu', 'gleu', 'rouge_1', 'rouge_2',
                     'rouge_3', 'rouge_4', 'rouge_5', 'rouge_l'],
    python_profile='local_default', row_checkpoints=True,
    pure_text_interruption_retries=1)
COSINE_EVALS = dict(EVAL_CAPABILITY,
    text_similarity=[*EVAL_CAPABILITY['text_similarity'], 'cosine'])
METEOR_EVALS = dict(COSINE_EVALS,
    text_similarity=[*EVAL_CAPABILITY['text_similarity'], 'meteor', 'cosine'])
COSINE_GRADER = dict(metric='cosine', model='qwen3-embedding-0.6b',
                     dimensions=1024, range=[0, 1], configured=True)
CHATKIT_RECORD = 'q4t-profile-business-v44'
CHATKIT_FORMAT = 'q4t-chatkit-source-v1'
CHATKIT_CAPABILITY = dict(selector='chatkit_beta=v1', client='/v1/chatkit',
    uploads='/v1/chatkit/attachments', grant_scope='project_user_workflow',
    client_tools='serial', thread_history=True, direct_document_upload=True)
FEEDBACK_CHATKIT = dict(CHATKIT_CAPABILITY, item_feedback=True, entity_mentions=True)
UPLOAD_CHATKIT = dict(FEEDBACK_CHATKIT, two_phase_document_upload=True)
CHATKIT_REVIEWED = {
    'primary': '62288a6044e8239640fa01bc9b1d52c43baaeac60a21fd890e5dabd5dfafd994',
    'light': '5ba0f338da57899669e6db3954c4124c98ffdc5d602819dee9921ecb92aa716c',
}
PREPARATION_RECORD = 'q4t-profile-business-v43'
PREPARATION_FORMAT = 'q4t-hosted-preparation-source-v1'
PREPARATION_CAPABILITY = dict(min_file_entries=2, max_files=50, source_pin_seconds=3600,
    worker_jobs=1, tenant_rotation=True, pending_attachment=True, session_failure_events=True,
    synchronous_fallback=True, core_readiness_dependency=False)
PREPARATION_REVIEWED = {
    'primary': 'fe389ddf35f8564241bdcc1e6884a221a765e33ce38ed0aedd6c387aa44ed6a1',
    'light': '042ec92da5594a72850730ef93f8b9c3c518a42b8c49de912a5281385fb3283f',
}
HOSTED_LIFECYCLE_RECORD = 'q4t-profile-business-v42'
HOSTED_LIFECYCLE_FORMAT = 'q4t-hosted-environment-lifecycle-source-v1'
HOSTED_LIFECYCLE_CAPABILITY = dict(prewarm_seconds=300, max_sessions=128,
    idle_seconds=1200, checkpoint_seconds=604800, live_event_retention=64,
    shared_files=True, turn_scoped_resume=True, pending_tool_keeps_active=True)
HOSTED_LIFECYCLE_REVIEWED = {
    'primary': '68481ee9e52c56bc0bd993214a52da4d1ebe654a28ab79ada05d7e30a5fbb1b0',
    'light': '99a16787d773574d10009467ccec6aaeeed421e365fbf22bde69a77d109e8ee7',
}
WEBHOOK_RECORD = 'q4t-profile-business-v41'
WEBHOOK_FORMAT = 'q4t-webhook-source-v1'
WEBHOOK_CAPABILITY = dict(policy_profile='q4t-webhook-delivery-policy-v1',
    endpoint='/v1/webhook_endpoints', event_types='/v1/webhook_event_types',
    delivery='at_least_once', max_retry_seconds=259200, https_only=True,
    request_override=False, core_readiness_dependency=False)
WEBHOOK_REVIEWED = {
    'primary': 'fb46c5e00a4d9a2d6cfa59e781ebe08fd8d684d8a51c3b9cb12474c5592726e9',
    'light': 'af923ee17d2cef62d6eefee8033a69b4d3fa4b6fb6400b49568c9cd6fa0b1fb1',
}
AUTOMATION_REVIEWED = {
    'primary': '39378d4ab67df2449d4f0953faf466c3be2d2a413b74c8abe57b79417aafa1d4',
    'light': 'ded04edfd79a1cd60454ae157a47c0f62ed02ddc81b85e563cfe8bc8b613cede',
}
AUTOMATION_RECORD = 'q4t-profile-business-v40'
AUTOMATION_FORMAT = 'q4t-agent-automation-source-v1'
AUTOMATION_CAPABILITY = dict(selector='agents=v1', endpoint='/v1/agents/automations',
    schedules=['once','periodic'], targets=['new_session','existing_session'],
    manual_invocations=True, session_tool='manage_automation', session_scope='creator_only',
    tool_receipt='atomic_with_mutation')
TRANSLATOR_RECORD = 'q4t-profile-business-v39'
TRANSLATOR_FORMAT = 'q4t-translation-transport-source-v1'
TRANSLATOR_CAPABILITY = dict(client_secrets='/v1/realtime/translations/client_secrets',
    websocket='/v1/realtime/translations', calls='/v1/realtime/translations/calls',
    webrtc_output='remote_audio_track', data_channel='optional',
    requires=['native_asr','text_model','native_tts'])
TRANSLATOR_REVIEWED = {
    'primary': '2845a42aa6265ef5dc85a6c7bff236e6147067166bee588623a46795ed340a3e',
    'light': 'ad144a7a4324c52b3caea26fb7270ab8a4c831999215cfa192602303506ce478',
}
CODE_RECORD = 'q4t-profile-business-v38'
CODE_FORMAT = 'q4t-interpreter-workspace-source-v1'
CODE_CAPABILITY = dict(runtime_requirement='system_cpython_3_12', workspace='/mnt/data',
                       skill_mount='/mnt/skills', session_state='files', responses_citations=True,
                       assistant_output_files=True, file_limit=256, file_bytes=8388608,
                       workspace_bytes=16777216, network='disabled')
CODE_REVIEWED = {
    'primary': '9f9b7800cfc6e92efe0ce6009767c4dc4d6237cafdc526c31bf2db8fec4c2a44',
    'light': 'a841cfa9cacd791bd8425eebb5652c87a72ce7328d44f079c9a547d5f17a55f0',
}
SKILLS_RECORD = 'q4t-profile-business-v37'
SKILLS_FORMAT = 'q4t-skill-workspace-source-v1'
SKILLS_CAPABILITY = dict(endpoint='/v1/containers', skills='/v1/skills', skill_versions=True,
                         skill_mount='immutable_snapshot', file_contents=True)
SKILLS_REVIEWED = {
    'primary': 'dab417dc1d87af8a07f9636a2748e5ae5da0528ffdaa9ed02426c6d8a5c1874d',
    'light': '00985afbf62b8a7d2521003e6830763ff35073ef53e1fef862e27c84c8501e90',
}
ASSISTANTS_RECORD = 'q4t-profile-business-v36'
ASSISTANTS_FORMAT = 'q4t-assistants-run-source-v1'
ASSISTANTS_CAPABILITY = dict(selector='assistants=v2', endpoint='/v1/assistants', threads='/v1/threads',
    messages='/v1/threads/{thread_id}/messages', runs='/v1/threads/{thread_id}/runs',
    run_steps=True, submit_tool_outputs=True)
ASSISTANTS_REVIEWED = {
    'primary': '2016b070e7fb19a74b4bd421d27141642de84336dd1f0b6f09de948677628881',
    'light': 'a43a354cc03ef066bbd100712284a6dccdfe3b332b4f02b3dd9a879e41d8f58d',
}
TRANSLATION_RECORD = 'q4t-profile-business-v35'
TRANSLATION_FORMAT = 'q4t-translation-realtime-source-v1'
TRANSLATION_CAPABILITY = dict(endpoint='/v1/audio/translations', models=['whisper-1', 'qwen3-asr-0.6b'],
    backend='native_asr_and_chat', language='english', configured=True,
    formats=['json','text','verbose_json','srt','vtt'], subtitles_require='aligner-model-dir')
TRANSLATION_REVIEWED = {
    'primary': '75d0e41fe4033bca234cffebed3163869a3e2b5cebf1315ba639c0c36461ac96',
    'light': 'b7951dcde8dcbb1b3d75886640f23c218a5f77003d534c16fbd1b5e7b81d5b69',
}
SUBAGENT_RECORD = 'q4t-profile-business-v34'
SUBAGENT_FORMAT = 'q4t-managed-subagent-source-v1'
SUBAGENT_REVIEWED = {
    'primary': {
        'bc31006134f64f662919accea942c0d675d9ef9e5ad4fee50879eb3c1f66a292',
        'aefe830b6cafa11377e50e22e9fe4775bf42df2b9c9a6a459b24dd62befd0a73',
    },
    'light': {
        '6929d4f5200e4e59e3c4402cc531029c069214c5f581ab318affde4804b67822',
        'c325c73cc2584ec49f03a24e5a9ae09e2162ec49d9c84726cd70fab9faf5cd6c',
    },
}
SUBAGENT_CAPABILITY = dict(selector='agents=v1', endpoint='/v1/agents/sessions/{session_id}/subagents',
                           reads=['list','retrieve','items','turns','turn','turn_items'],
                           lifecycle=['create','interrupt','close','resume'], turn_events=True, session_memory=True)
MANAGED_TOOL_REVIEWED = {
    'primary': 'a861225ac8bf4e9216fc7670b152039340237ab83e8f002854c8f92d2cb58cc2',
    'light': '190809a136db0c5f0dec62fc808cd39df9db137470cf374da18640fe9801a13b',
}
ARTIFACT_CAPABILITY = dict(selector='agents=v1', source='/workspace/outputs/', immutable=True,
                           operations=['list', 'retrieve', 'content', 'delete'])
ARTIFACT_REVIEWED = {
    'primary': '9134b3c35009291ee215d9d807508c0171001eddc6aa8e01ec2f3111a0fb1f32',
    'light': '8ef5c5c0378b0c1ffafc830755607e43fbad9679e98bf6a11b66f5cfc09cb0d0',
}
WORKSPACE_CAPABILITY = dict(selector='agents=v1', prewarm_seconds=300,
                            idempotency_seconds=86400, workspace_files=True,
                            network=['disabled'], between_turn_writes=True)
WORKSPACE_REVIEWED = {
    'primary': {
        '405210114da0add45510e800d673dff2176f62fd8123e78a0a74ac80c33f65ac',
        '6e28e44b71aab96b044d30301e8b9aa2a36fe882031e4a35d350efa10bd3f846',
        'a4641474c6326b0fd6c40faed6ff8eea95fa1c4a70277dd2061cb9f95d430faa',
    },
    'light': {
        'b2051c6ba5674639ed476bf988487509fc9860aa4561bfc76c27eb12f4629f70',
        '994c7b2df26b9c275feec6ff859995ea50d92113cee096f764ac1cbacb90b9e5',
        '9d5abc3509687c8f38d690e97c111b80dfc5e07fd0fd47be0976608624182803',
    },
}
ENVIRONMENT_RECORD = 'q4t-profile-business-v30'
ENVIRONMENT_FORMAT = 'q4t-agent-environment-template-source-v1'
TEMPLATE_CAPABILITY = dict(selector='agents=v1', operations=['create','retrieve','update','list','delete'],
                           confidential_definition='sealed', default_network='disabled')
SESSION_TRACE_CAPABILITY = dict(selector='agents=v1', endpoint='/v1/agents/sessions/{session_id}/traces',
                                format='otlp_json', anchor='root_turn_id', published_only=True)
ENVIRONMENT_REVIEWED = {
    'primary': '2dfe88998e517324a5cb71f02a3cc6d3135157caca3ae49d076755aa196a453f',
    'light': '608e130e4026322b69666b27572caee1c53d7558bf279771ee700c19f95f5125',
}
OAUTH_RECORD = 'q4t-profile-business-v29'
OAUTH_FORMAT = 'q4t-vault-oauth-profile-source-v1'
SESSION_CAPABILITY = dict(selector='agents=v1', endpoint='/v1/agents/sessions',
    environments=['none'], tool_types=['function'], stream=True,
    idempotent_input_events=True, cancel_turn=True, storage='authenticated_client')
SESSION_REVIEWED = {
    'primary': '3d6691759a569a94a7f9aaaa010f6eacc7bf10ca798a220b015139d73248e329',
    'light': '5c3e6a8a050d64e4da85319ea7bbb23aff80a80a72952c555f348599f151bafe',
}
VAULT_SESSION = dict(SESSION_CAPABILITY, tool_types=['function', 'mcp'],
    mcp=dict(connection_origin='service', transport='http',
             vault_auth=['static_bearer', 'mcp_oauth_access_token']))
OAUTH_SESSION = dict(VAULT_SESSION, mcp=dict(VAULT_SESSION['mcp'],
    vault_auth=[*VAULT_SESSION['mcp']['vault_auth'], 'mcp_oauth_refresh']))
WORKSPACE_SESSION = dict(OAUTH_SESSION, environments=['none', 'openai_hosted'])
MANAGED_TOOL_SESSION = dict(WORKSPACE_SESSION, tool_types=['function', 'mcp', 'tool_search', 'web_search'],
                            time_awareness='utc_at_each_model_step')
OAUTH_REVIEWED = {
    'primary': '1fb036ff722a21719546d1b042298cc91e489ecd9dc30ddcfb8602e546c683ef',
    'light': 'cc67e878110002a8be19fa7fbf61fe32d82b098731e570bf2008e8d0dfa54517',
}
VAULT_CAPABILITY = dict(selector='agents=v1', endpoint='/v1/vaults',
    operations=['create', 'retrieve', 'update', 'list', 'delete'],
    storage='authenticated_client', lifecycle='archive',
    credentials=dict(auth=['mcp_oauth', 'static_bearer', 'environment_variable'],
                     write_only=True, rotation=True, archive_cascade=True))
VAULT_REVIEWED = {
    'primary': '2849d28c117d197f0ceb0bc6f3a6a43d63f2a5f0173766f82eae0399bb75e939',
    'light': 'e76621fdd0353aee0007baf9d55ae55c6c256b121be9ec0194757bf7e95a9c69',
}
REGISTRATION_CAPABILITY = dict(selector='agents=v1', endpoint='/v1/agents',
    operations=['create','retrieve','update','list','delete'],
    storage='authenticated_client', retention='until_deleted', tool_list_max_bytes=3145728)
REGISTRATION_REVIEWED = {
    'primary': 'd957150126ea565ce9d23c4b8707100cae80f95fd1b4ab5c81d5021e916565e1',
    'light': '2e68838e87b3fe8fb4f0b578269dac10ccb9fc000a34b490a57562613bff0736',
}

REFRESH_REVIEWED = {
    'primary': 'a759ecb078ce7791679061f24560ec4a0c9622e47732ab7dd675c97fdf4fe49f',
    'light': '5265a9815da252b78560b391e1cb2b441ae35e9c8e2cbc89d450e6e1a0e99dd5',
}
AGENT_REVIEWED = {
    'primary': 'fa7353fa12ef7aef3514e25cb97ecff0bffa49e260267296ceb4ff6ee179cbad',
    'light': 'de3a519c4411138d02a6d863704d1c8142a5bb0334257ad35b0a99e81f692f06',
}
REUSE_FORMAT = {RECORD_FORMAT: FORMAT, BETA_RECORD_FORMAT: BETA_FORMAT,
                AGENT_RECORD_FORMAT: AGENT_FORMAT, REGISTRATION_RECORD: REGISTRATION_FORMAT,
                SESSION_RECORD: SESSION_FORMAT, VAULT_RECORD: VAULT_FORMAT,
                OAUTH_RECORD: OAUTH_FORMAT, ENVIRONMENT_RECORD: ENVIRONMENT_FORMAT,
                WORKSPACE_RECORD: WORKSPACE_FORMAT, ARTIFACT_RECORD: ARTIFACT_FORMAT,
                MANAGED_TOOL_RECORD: MANAGED_TOOL_FORMAT, SUBAGENT_RECORD: SUBAGENT_FORMAT,
                TRANSLATION_RECORD: TRANSLATION_FORMAT, ASSISTANTS_RECORD: ASSISTANTS_FORMAT,
                SKILLS_RECORD: SKILLS_FORMAT, CODE_RECORD: CODE_FORMAT,
                TRANSLATOR_RECORD: TRANSLATOR_FORMAT, AUTOMATION_RECORD: AUTOMATION_FORMAT,
                WEBHOOK_RECORD: WEBHOOK_FORMAT, HOSTED_LIFECYCLE_RECORD: HOSTED_LIFECYCLE_FORMAT,
                PREPARATION_RECORD: PREPARATION_FORMAT, CHATKIT_RECORD: CHATKIT_FORMAT,
                EVAL_RECORD: EVAL_FORMAT, COSINE_RECORD: COSINE_FORMAT,
                SAFETY_RECORD: SAFETY_FORMAT, HISTORY_RECORD: HISTORY_FORMAT,
                METEOR_RECORD: METEOR_FORMAT, FEEDBACK_RECORD: FEEDBACK_FORMAT,
                UPLOAD_RECORD: UPLOAD_FORMAT, PAGINATION_RECORD: PAGINATION_FORMAT,
                COMPOSER_RECORD: COMPOSER_FORMAT, CHARACTER_RECORD: CHARACTER_FORMAT, TRACK_RECORD: TRACK_FORMAT,
                TYPED_HISTORY_RECORD: TYPED_HISTORY_FORMAT,
                STORED_REFUSAL_RECORD: STORED_REFUSAL_FORMAT,
                CHATKIT_RETRY_RECORD: CHATKIT_RETRY_FORMAT,
                CHATKIT_ACTIONS_RECORD: CHATKIT_ACTIONS_FORMAT,
                CHATKIT_BROWSER_RECORD: CHATKIT_BROWSER_FORMAT,
                CHATKIT_GENERATION_RECORD: CHATKIT_GENERATION_FORMAT,
                CHATKIT_WORKFLOW_RECORD: CHATKIT_WORKFLOW_FORMAT,
                CHATKIT_IMAGE_RECORD: CHATKIT_IMAGE_FORMAT,
                CHATKIT_WIDGET_RECORD: CHATKIT_WIDGET_FORMAT,
                SESSION_CONTROL_RECORD: SESSION_CONTROL_FORMAT,
                MEDIA_HANDOFF_RECORD: MEDIA_HANDOFF_FORMAT,
                VISUAL_ANSWER_RECORD: VISUAL_ANSWER_FORMAT, FRAME_RECORD: FRAME_FORMAT,
                EVAL_CANCEL_RECORD: EVAL_CANCEL_FORMAT, RESPONSE_FAILURE_RECORD: RESPONSE_FAILURE_FORMAT,
                VIDEO_CLIP_RECORD: VIDEO_CLIP_FORMAT, REGION_RECORD: REGION_FORMAT,
                CHATKIT_IMAGE_DOMAINS_RETAINED_RECORD: CHATKIT_IMAGE_DOMAINS_RETAINED_FORMAT,
                REALTIME_CREDENTIAL_RETAINED_RECORD: REALTIME_CREDENTIAL_RETAINED_FORMAT,
                WORD_AUDIO_RETAINED_RECORD: WORD_AUDIO_RETAINED_FORMAT,
                CHATKIT_SCOPE_RETAINED_RECORD: CHATKIT_SCOPE_RETAINED_FORMAT,
                CHATKIT_STATUS_RETAINED_RECORD: CHATKIT_STATUS_RETAINED_FORMAT,
                EVAL_LABEL_RETAINED_RECORD: EVAL_LABEL_RETAINED_FORMAT,
                CHATKIT_IMAGE_DOMAINS_PRIMARY_RECORD: CHATKIT_IMAGE_DOMAINS_PRIMARY_FORMAT,
                REALTIME_CREDENTIAL_PRIMARY_RECORD: REALTIME_CREDENTIAL_PRIMARY_FORMAT,
                WORD_AUDIO_PRIMARY_RECORD: WORD_AUDIO_PRIMARY_FORMAT,
                CHATKIT_SCOPE_PRIMARY_RECORD: CHATKIT_SCOPE_PRIMARY_FORMAT,
                CHATKIT_STATUS_PRIMARY_RECORD: CHATKIT_STATUS_PRIMARY_FORMAT,
                EVAL_LABEL_PRIMARY_RECORD: EVAL_LABEL_PRIMARY_FORMAT,
                EVAL_RUN_FROZEN_RANGE_RECORD: EVAL_RUN_FROZEN_RANGE_FORMAT,
                EVAL_RUN_ADMISSION_RECORD: EVAL_RUN_ADMISSION_FORMAT,
                EVAL_SCORE_RANGE_RECORD: EVAL_SCORE_RANGE_FORMAT,
                CHAT_MEDIA_SOURCE_RECORD: CHAT_MEDIA_SOURCE_FORMAT,
                MEDIAWIKI_LAG_RECORD: MEDIAWIKI_LAG_FORMAT,
                MEDIAWIKI_FULLTEXT_RECORD: MEDIAWIKI_FULLTEXT_FORMAT,
                CHATKIT_ATTACHMENT_PROJECTION_RECORD: CHATKIT_ATTACHMENT_PROJECTION_FORMAT,
                CHATKIT_THREAD_METADATA_RECORD: CHATKIT_THREAD_METADATA_FORMAT,
                CHAT_AUDIO_PARTS_RECORD: CHAT_AUDIO_PARTS_FORMAT,
                CACHED_BATCH_OUTPUT_RECORD: CACHED_BATCH_OUTPUT_FORMAT,
                TEXT_PREFILL_HANDOFF_RECORD: TEXT_PREFILL_HANDOFF_FORMAT,
                SPEECH_REQUEST_SAMPLING_RECORD: SPEECH_REQUEST_SAMPLING_FORMAT,
                LEGACY_TOOL_HISTORY_RECORD: LEGACY_TOOL_HISTORY_FORMAT,
                CHAT_TOOL_HISTORY_ERRORS_RECORD: CHAT_TOOL_HISTORY_ERRORS_FORMAT,
                SPEECH_WEIGHT_UPLOAD_RECORD: SPEECH_WEIGHT_UPLOAD_FORMAT,
                FILE_EXPIRATION_RECORD: FILE_EXPIRATION_FORMAT,
                CHATKIT_COMMIT_RECORD: CHATKIT_COMMIT_FORMAT,
                AMBIGUOUS_WRITE_RECORD: AMBIGUOUS_WRITE_FORMAT,
                STORE_INITIALIZATION_RECORD: STORE_INITIALIZATION_FORMAT,
                RESPONSES_BUDGET_RECORD: RESPONSES_BUDGET_FORMAT,
                HOSTED_HISTORY_RECORD: HOSTED_HISTORY_FORMAT,
                CHATKIT_HISTORY_RECORD: CHATKIT_HISTORY_FORMAT,
                FRAMING_RECORD: FRAMING_FORMAT,
                ASSET_MEMORY_RECORD: ASSET_MEMORY_FORMAT,
                CHATKIT_LIMIT_RECORD: CHATKIT_LIMIT_FORMAT,
                CHATKIT_DELEGATION_RECORD: CHATKIT_DELEGATION_FORMAT,
                ASYNC_POOL_RECORD: ASYNC_POOL_FORMAT,
                MEDIAWIKI_RECORD: MEDIAWIKI_FORMAT,
                CHATKIT_ADMISSION_RECORD: CHATKIT_ADMISSION_FORMAT,
                CHATKIT_QUOTE_RECORD: CHATKIT_QUOTE_FORMAT,
                CHATKIT_SCHEMA_RECORD: CHATKIT_SCHEMA_FORMAT,
                WORKFLOW_PROGRAM_RECORD: WORKFLOW_PROGRAM_FORMAT,
                WORKFLOW_MCP_RECORD: WORKFLOW_MCP_FORMAT,
                SPEECH_SELECTION_RECORD: SPEECH_SELECTION_FORMAT,
                PROMPT_VOICE_RECORD: PROMPT_VOICE_FORMAT,
                WEB_PREVIEW_RECORD: WEB_PREVIEW_FORMAT,
                MEDIA_DISCOVERY_RECORD: MEDIA_DISCOVERY_FORMAT,
                OUTBOUND_SIP_RECORD: OUTBOUND_SIP_FORMAT,
                TRANSCRIPTION_CREDENTIAL_RECORD: TRANSCRIPTION_CREDENTIAL_FORMAT,
                VECTOR_BATCH_RECORD: VECTOR_BATCH_FORMAT,
                HOSTED_SKILL_RECORD: HOSTED_SKILL_FORMAT,
                VECTOR_FILE_HANDOFF_RECORD: VECTOR_FILE_HANDOFF_FORMAT,
                VAULT_NAME_RECORD: VAULT_NAME_FORMAT,
                VAULT_METADATA_RECORD: VAULT_METADATA_FORMAT,
                METADATA_FILTER_RECORD: METADATA_FILTER_FORMAT,
                CHATKIT_TICKET_RECORD: CHATKIT_TICKET_FORMAT,
                GRAPHICS_RECORD: GRAPHICS_FORMAT,
                VECTOR_EXPIRATION_RECORD: VECTOR_EXPIRATION_FORMAT,
                ENVIRONMENT_FILE_PAGE_RECORD: ENVIRONMENT_FILE_PAGE_FORMAT,
                VOICE_DELETION_RECORD: VOICE_DELETION_FORMAT,
                VECTOR_INGESTION_RECORD: VECTOR_INGESTION_FORMAT,
                STORE_VIEWS_RECORD: STORE_VIEWS_FORMAT,
                COMPLETION_LIMIT_RECORD: COMPLETION_LIMIT_FORMAT,
                PROJECTION_RECORD: PROJECTION_FORMAT,
                PRODUCER_RECORD: PRODUCER_FORMAT,
                OVERLAP_DISCOVERY_RECORD: OVERLAP_DISCOVERY_FORMAT,
                STREAM_TEXT_RECORD: STREAM_TEXT_FORMAT,
                WEB_PROVIDER_RECORD: WEB_PROVIDER_FORMAT,
                BATCH_CANCEL_RECORD: BATCH_CANCEL_FORMAT,
                DIAGNOSTIC_OUTPUT_RECORD: DIAGNOSTIC_OUTPUT_FORMAT,
                UPLOAD_COMPLETION_RECORD: UPLOAD_COMPLETION_FORMAT,
                PENDING_BROWSER_RECORD: PENDING_BROWSER_FORMAT,
                ASSET_RETRIEVAL_RECORD: ASSET_RETRIEVAL_FORMAT,
                CURSOR_PAGE_RECORD: CURSOR_PAGE_FORMAT,
                AGENT_TURN_CACHE_RECORD: AGENT_TURN_CACHE_FORMAT,
                RECORDING_DOWNLOAD_RECORD: RECORDING_DOWNLOAD_FORMAT,
                NODE_SDK_RECORD: NODE_SDK_FORMAT,
                PROGRAM_SDK_RECORD: PROGRAM_SDK_FORMAT,
                COMPACT_MEDIA_RECORD: COMPACT_MEDIA_FORMAT,
                COMPACT_WINDOW_RECORD: COMPACT_WINDOW_FORMAT,
                MCP_ERROR_RECORD: MCP_ERROR_FORMAT,
                CACHE_RETENTION_RECORD: CACHE_RETENTION_FORMAT,
                LAYER_RECORD: LAYER_FORMAT,
                INTERRUPTED_RETRY_RECORD: INTERRUPTED_RETRY_FORMAT,
                GRID_RECORD: GRID_FORMAT,
                FORK_RECORD: FORK_FORMAT,
                CLIENT_SHELL_RECORD: CLIENT_SHELL_FORMAT,
                PATCH_RECORD: PATCH_FORMAT,
                LOCAL_SHELL_RECORD: LOCAL_SHELL_FORMAT,
                APPROVAL_IDS_RECORD: APPROVAL_IDS_FORMAT,
                COMPACT_RECORD: COMPACT_FORMAT,
                PARTS_RECORD: PARTS_FORMAT,
                NULL_HISTORY_RECORD: NULL_HISTORY_FORMAT,
                TOOL_MAP_RECORD: TOOL_MAP_FORMAT}
# Shared by the qualification writer and the managed acceptance reader.
ACCEPTANCE_LABELS = {
    RECORD_FORMAT: 'ACCEPT_LIVE_PRIMARY_LIGHT',
    BETA_RECORD_FORMAT: 'ACCEPT_RESPONSES_BETA_PRIMARY_LIGHT',
    AGENT_RECORD_FORMAT: 'ACCEPT_HOSTED_AGENTS_PRIMARY_LIGHT',
    REGISTRATION_RECORD: 'ACCEPT_AGENT_REGISTRATION_PRIMARY_LIGHT',
    SESSION_RECORD: 'ACCEPT_AGENT_SESSIONS_PRIMARY_LIGHT',
    VAULT_RECORD: 'ACCEPT_AGENT_VAULTS_PRIMARY_LIGHT',
    OAUTH_RECORD: 'ACCEPT_VAULT_OAUTH_PRIMARY_LIGHT',
    ENVIRONMENT_RECORD: 'ACCEPT_ENVIRONMENT_TEMPLATES_PRIMARY_LIGHT',
    WORKSPACE_RECORD: 'ACCEPT_HOSTED_WORKSPACES_PRIMARY_LIGHT',
    ARTIFACT_RECORD: 'ACCEPT_SESSION_ARTIFACTS_PRIMARY_LIGHT',
    MANAGED_TOOL_RECORD: 'ACCEPT_MANAGED_SESSION_TOOLS_PRIMARY_LIGHT',
    SUBAGENT_RECORD: 'ACCEPT_SUBAGENT_PRIMARY_LIGHT',
    TRANSLATION_RECORD: 'ACCEPT_TRANSLATION_REALTIME_PRIMARY_LIGHT',
    ASSISTANTS_RECORD: 'ACCEPT_ASSISTANTS_PRIMARY_LIGHT',
    SKILLS_RECORD: 'ACCEPT_SKILLS_PRIMARY_LIGHT',
    CODE_RECORD: 'ACCEPT_INTERPRETER_PRIMARY_LIGHT',
    TRANSLATOR_RECORD: 'ACCEPT_TRANSLATION_TRANSPORTS_PRIMARY_LIGHT',
    AUTOMATION_RECORD: 'ACCEPT_AUTOMATION_PRIMARY_LIGHT',
    WEBHOOK_RECORD: 'ACCEPT_WEBHOOK_PRIMARY_LIGHT',
    HOSTED_LIFECYCLE_RECORD: 'ACCEPT_HOSTED_ENVIRONMENT_LIFECYCLE_PRIMARY_LIGHT',
    PREPARATION_RECORD: 'ACCEPT_HOSTED_PREPARATION_PRIMARY_LIGHT',
    RESPONSE_FAILURE_RECORD: 'ACCEPT_RESPONSE_FAILURE_PRIMARY_LIGHT',
    VIDEO_CLIP_RECORD: 'ACCEPT_VIDEO_CLIP_PRIMARY_LIGHT',
    CHATKIT_IMAGE_DOMAINS_RETAINED_RECORD: 'ACCEPT_CHATKIT_IMAGE_DOMAINS_RETAINED_TLS_PRIMARY_LIGHT',
    REALTIME_CREDENTIAL_RETAINED_RECORD: 'ACCEPT_REALTIME_CREDENTIAL_RETAINED_TLS_PRIMARY_LIGHT',
    WORD_AUDIO_RETAINED_RECORD: 'ACCEPT_WORD_AUDIO_RETAINED_TLS_PRIMARY_LIGHT',
    CHATKIT_SCOPE_RETAINED_RECORD: 'ACCEPT_CHATKIT_SCOPE_RETAINED_TLS_PRIMARY_LIGHT',
    CHATKIT_STATUS_RETAINED_RECORD: 'ACCEPT_CHATKIT_STATUS_RETAINED_TLS_PRIMARY_LIGHT',
    EVAL_LABEL_RETAINED_RECORD: 'ACCEPT_EVAL_LABEL_RETAINED_TLS_PRIMARY_LIGHT',
    CHATKIT_IMAGE_DOMAINS_PRIMARY_RECORD: 'ACCEPT_CHATKIT_IMAGE_DOMAINS_PRIMARY_TLS_PRIMARY_LIGHT',
    REALTIME_CREDENTIAL_PRIMARY_RECORD: 'ACCEPT_REALTIME_CREDENTIAL_PRIMARY_TLS_PRIMARY_LIGHT',
    WORD_AUDIO_PRIMARY_RECORD: 'ACCEPT_WORD_AUDIO_PRIMARY_TLS_PRIMARY_LIGHT',
    CHATKIT_SCOPE_PRIMARY_RECORD: 'ACCEPT_CHATKIT_SCOPE_PRIMARY_TLS_PRIMARY_LIGHT',
    CHATKIT_STATUS_PRIMARY_RECORD: 'ACCEPT_CHATKIT_STATUS_PRIMARY_TLS_PRIMARY_LIGHT',
    EVAL_LABEL_PRIMARY_RECORD: 'ACCEPT_EVAL_LABEL_PRIMARY_TLS_PRIMARY_LIGHT',
    EVAL_RUN_FROZEN_RANGE_RECORD: 'ACCEPT_EVAL_RUN_FROZEN_RANGE_TLS_PRIMARY_LIGHT',
    EVAL_RUN_ADMISSION_RECORD: 'ACCEPT_EVAL_RUN_ADMISSION_TLS_PRIMARY_LIGHT',
    EVAL_SCORE_RANGE_RECORD: 'ACCEPT_EVAL_SCORE_RANGE_TLS_PRIMARY_LIGHT',
    CHAT_MEDIA_SOURCE_RECORD: 'ACCEPT_CHAT_MEDIA_SOURCE_TLS_PRIMARY_LIGHT',
    MEDIAWIKI_LAG_RECORD: 'ACCEPT_MEDIAWIKI_LAG_TLS_PRIMARY_LIGHT',
    MEDIAWIKI_FULLTEXT_RECORD: 'ACCEPT_MEDIAWIKI_FULLTEXT_TLS_PRIMARY_LIGHT',
    CHATKIT_ATTACHMENT_PROJECTION_RECORD: 'ACCEPT_CHATKIT_ATTACHMENT_PROJECTION_TLS_PRIMARY_LIGHT',
    CHATKIT_THREAD_METADATA_RECORD: 'ACCEPT_CHATKIT_THREAD_METADATA_TLS_PRIMARY_LIGHT',
    CHAT_AUDIO_PARTS_RECORD: 'ACCEPT_CHAT_AUDIO_HISTORY_PARTS_TLS_PRIMARY_LIGHT',
    CACHED_BATCH_OUTPUT_RECORD: 'ACCEPT_CACHED_CHAT_BATCH_TLS_PRIMARY_LIGHT',
    TEXT_PREFILL_HANDOFF_RECORD: 'ACCEPT_TEXT_PREFILL_CACHE_HANDOFF_TLS_PRIMARY_LIGHT',
    SPEECH_REQUEST_SAMPLING_RECORD: 'ACCEPT_NATIVE_SPEECH_SAMPLING_TLS_PRIMARY_LIGHT',
    LEGACY_TOOL_HISTORY_RECORD: 'ACCEPT_LEGACY_TOOL_HISTORY_FIELDS_TLS_PRIMARY_LIGHT',
    CHAT_TOOL_HISTORY_ERRORS_RECORD: 'ACCEPT_CHAT_TOOL_HISTORY_FIELDS_TLS_PRIMARY_LIGHT',
    SPEECH_WEIGHT_UPLOAD_RECORD: 'ACCEPT_SPEECH_WEIGHT_HEADROOM_NATIVE_TLS_PRIMARY_LIGHT',
    FILE_EXPIRATION_RECORD: 'ACCEPT_FILES_EXPIRATION_NATIVE_TLS_PRIMARY_LIGHT',
    CHATKIT_COMMIT_RECORD: 'ACCEPT_CHATKIT_COMMIT_OUTCOME_NATIVE_TLS_PRIMARY_LIGHT',
    AMBIGUOUS_WRITE_RECORD: 'ACCEPT_AMBIGUOUS_WRITE_NATIVE_TLS_PRIMARY_LIGHT',
    STORE_INITIALIZATION_RECORD: 'ACCEPT_OBJECT_STORE_INITIALIZATION_NATIVE_TLS_PRIMARY_LIGHT',
    RESPONSES_BUDGET_RECORD: 'ACCEPT_RESPONSES_INPUT_BUDGET_NATIVE_TLS_PRIMARY_LIGHT',
    HOSTED_HISTORY_RECORD: 'ACCEPT_RESPONSES_HOSTED_HISTORY_NATIVE_TLS_PRIMARY_LIGHT',
    CHATKIT_HISTORY_RECORD: 'ACCEPT_CHATKIT_CALL_HISTORY_NATIVE_TLS_PRIMARY_LIGHT',
    FRAMING_RECORD: 'ACCEPT_RESPONSE_FRAMING_NATIVE_TLS_PRIMARY_LIGHT',
    ASSET_MEMORY_RECORD: 'ACCEPT_OPTIONAL_ASSET_MEMORY_NATIVE_TLS_PRIMARY_LIGHT',
    CHATKIT_LIMIT_RECORD: 'ACCEPT_CHATKIT_BUDGET_ERRORS_NATIVE_TLS_PRIMARY_LIGHT',
    CHATKIT_DELEGATION_RECORD: 'ACCEPT_CHATKIT_DELEGATION_NATIVE_TLS_PRIMARY_LIGHT',
    ASYNC_POOL_RECORD: 'ACCEPT_ASYNC_POOL_NATIVE_TLS_PRIMARY_LIGHT',
    MEDIAWIKI_RECORD: 'ACCEPT_MEDIAWIKI_SEARCH_NATIVE_TLS_PRIMARY_LIGHT',
    CHATKIT_ADMISSION_RECORD: 'ACCEPT_CHATKIT_BROWSER_REQUEST_NATIVE_TLS_PRIMARY_LIGHT',
    CHATKIT_QUOTE_RECORD: 'ACCEPT_CHATKIT_QUOTED_INPUT_NATIVE_TLS_PRIMARY_LIGHT',
    CHATKIT_SCHEMA_RECORD: 'ACCEPT_CHATKIT_OUTPUT_SCHEMA_NATIVE_TLS_PRIMARY_LIGHT',
    WORKFLOW_PROGRAM_RECORD: 'ACCEPT_REGISTERED_APPLICATION_PROGRAMS_NATIVE_TLS_PRIMARY_LIGHT',
    WORKFLOW_MCP_RECORD: 'ACCEPT_REGISTERED_CHATKIT_MCP_NATIVE_TLS_PRIMARY_LIGHT',
    SPEECH_SELECTION_RECORD: 'ACCEPT_CONFIGURED_SPEECH_VOICES_NATIVE_TLS_PRIMARY_LIGHT',
    PROMPT_VOICE_RECORD: 'ACCEPT_PROMPT_VOICE_NATIVE_TLS_PRIMARY_LIGHT',
    WEB_PREVIEW_RECORD: 'ACCEPT_PREVIEW_SEARCH_PRIMARY_LIGHT',
    MEDIA_DISCOVERY_RECORD: 'ACCEPT_MEDIA_DISCOVERY_PRIMARY_LIGHT',
    OUTBOUND_SIP_RECORD: 'ACCEPT_OUTBOUND_SIP_PRIMARY_LIGHT',
    TRANSCRIPTION_CREDENTIAL_RECORD: 'ACCEPT_REALTIME_CREDENTIAL_PRIMARY_LIGHT',
    VECTOR_BATCH_RECORD: 'ACCEPT_VECTOR_BATCH_PRIMARY_LIGHT',
    HOSTED_SKILL_RECORD: 'ACCEPT_HOSTED_SKILL_PRIMARY_LIGHT',
    VECTOR_FILE_HANDOFF_RECORD: 'ACCEPT_VECTOR_FILE_HANDOFF_PRIMARY_LIGHT',
    VAULT_NAME_RECORD: 'ACCEPT_VAULT_NAME_PRIMARY_LIGHT',
    VAULT_METADATA_RECORD: 'ACCEPT_VAULT_METADATA_PRIMARY_LIGHT',
    METADATA_FILTER_RECORD: 'ACCEPT_METADATA_FILTER_PRIMARY_LIGHT',
    CHATKIT_TICKET_RECORD: 'ACCEPT_CHATKIT_TICKET_PRIMARY_LIGHT',
    GRAPHICS_RECORD: 'ACCEPT_VIDEO_GRAPHICS_PRIMARY_LIGHT',
    VECTOR_EXPIRATION_RECORD: 'ACCEPT_VECTOR_EXPIRATION_PRIMARY_LIGHT',
    ENVIRONMENT_FILE_PAGE_RECORD: 'ACCEPT_ENVIRONMENT_FILE_PAGE_PRIMARY_LIGHT',
    VOICE_DELETION_RECORD: 'ACCEPT_VOICE_DELETION_PRIMARY_LIGHT',
    VECTOR_INGESTION_RECORD: 'ACCEPT_VECTOR_INGESTION_PRIMARY_LIGHT',
    STORE_VIEWS_RECORD: 'ACCEPT_VECTOR_STORE_VIEWS_PRIMARY_LIGHT',
    COMPLETION_LIMIT_RECORD: 'ACCEPT_COMPLETION_LIMIT_PRIMARY_LIGHT',
    PROJECTION_RECORD: 'ACCEPT_RESPONSE_PROJECTIONS_PRIMARY_LIGHT',
    PRODUCER_RECORD: 'ACCEPT_RESPONSE_PRODUCERS_PRIMARY_LIGHT',
    OVERLAP_DISCOVERY_RECORD: 'ACCEPT_OVERLAP_DISCOVERY_PRIMARY_LIGHT',
    STREAM_TEXT_RECORD: 'ACCEPT_STREAM_TEXT_PRIMARY_LIGHT',
    WEB_PROVIDER_RECORD: 'ACCEPT_WEB_PROVIDER_PRIMARY_LIGHT',
    BATCH_CANCEL_RECORD: 'ACCEPT_BATCH_CANCEL_PRIMARY_LIGHT',
    DIAGNOSTIC_OUTPUT_RECORD: 'ACCEPT_DIAGNOSTIC_OUTPUT_PRIMARY_LIGHT',
    UPLOAD_COMPLETION_RECORD: 'ACCEPT_UPLOAD_COMPLETION_PRIMARY_LIGHT',
    PENDING_BROWSER_RECORD: 'ACCEPT_PENDING_BROWSER_PRIMARY_LIGHT',
    ASSET_RETRIEVAL_RECORD: 'ACCEPT_ASSET_RETRIEVAL_PRIMARY_LIGHT',
    CURSOR_PAGE_RECORD: 'ACCEPT_CURSOR_PAGE_PRIMARY_LIGHT',
    AGENT_TURN_CACHE_RECORD: 'ACCEPT_AGENT_TURN_CACHE_PRIMARY_LIGHT',
    RECORDING_DOWNLOAD_RECORD: 'ACCEPT_RECORDING_DOWNLOAD_PRIMARY_LIGHT',
    NODE_SDK_RECORD: 'ACCEPT_NODE_SDK_PRIMARY_LIGHT',
    PROGRAM_SDK_RECORD: 'ACCEPT_PROGRAM_SDK_PRIMARY_LIGHT',
    COMPACT_MEDIA_RECORD: 'ACCEPT_COMPACT_MEDIA_PRIMARY_LIGHT',
    COMPACT_WINDOW_RECORD: 'ACCEPT_COMPACT_WINDOW_PRIMARY_LIGHT',
    MCP_ERROR_RECORD: 'ACCEPT_MCP_ERROR_READERS_PRIMARY_LIGHT',
    CACHE_RETENTION_RECORD: 'ACCEPT_RESPONSE_CACHE_RETENTION_PRIMARY_LIGHT',
    LAYER_RECORD: 'ACCEPT_VIDEO_LAYER_PRIMARY_LIGHT',
    INTERRUPTED_RETRY_RECORD: 'ACCEPT_CHATKIT_INTERRUPTED_RETRY_PRIMARY_LIGHT',
    GRID_RECORD: 'ACCEPT_VIDEO_TRACK_GRID_PRIMARY_LIGHT',
    FORK_RECORD: 'ACCEPT_PROGRAM_FORK_PRIMARY_LIGHT',
    CLIENT_SHELL_RECORD: 'ACCEPT_CLIENT_SHELL_PRIMARY_LIGHT',
    PATCH_RECORD: 'ACCEPT_CLIENT_PATCH_PRIMARY_LIGHT',
    LOCAL_SHELL_RECORD: 'ACCEPT_LOCAL_SHELL_PRIMARY_LIGHT',
    APPROVAL_IDS_RECORD: 'ACCEPT_MCP_APPROVAL_IDENTIFIERS_PRIMARY_LIGHT',
    COMPACT_RECORD: 'ACCEPT_CONVERSATION_COMPACTION_PRIMARY_LIGHT',
    PARTS_RECORD: 'ACCEPT_STORED_CONTENT_PARTS_PRIMARY_LIGHT',
    NULL_HISTORY_RECORD: 'ACCEPT_NULL_ASSISTANT_HISTORY_PRIMARY_LIGHT',
    TOOL_MAP_RECORD: 'ACCEPT_TOOL_MAP_PRIMARY_LIGHT',
    REGION_RECORD: 'ACCEPT_QUICKDRAW_REGION_PRIMARY_LIGHT',
    EVAL_CANCEL_RECORD: 'ACCEPT_EVAL_CANCEL_PRIMARY_LIGHT',
    FRAME_RECORD: 'ACCEPT_VISUAL_FRAME_PRIMARY_LIGHT',
    VISUAL_ANSWER_RECORD: 'ACCEPT_VISUAL_ANSWER_PRIMARY_LIGHT',
    MEDIA_HANDOFF_RECORD: 'ACCEPT_RESPONSE_MEDIA_PRIMARY_LIGHT',
    SESSION_CONTROL_RECORD: 'ACCEPT_AGENT_SESSION_CONTROL_PRIMARY_LIGHT',
    CHATKIT_WIDGET_RECORD: 'ACCEPT_CHATKIT_WIDGET_PRIMARY_LIGHT',
    CHATKIT_IMAGE_RECORD: 'ACCEPT_CHATKIT_IMAGE_PRIMARY_LIGHT',
    CHATKIT_WORKFLOW_RECORD: 'ACCEPT_CHATKIT_WORKFLOW_PRIMARY_LIGHT',
    CHATKIT_GENERATION_RECORD: 'ACCEPT_CHATKIT_GENERATION_PRIMARY_LIGHT',
    CHATKIT_BROWSER_RECORD: 'ACCEPT_CHATKIT_BROWSER_PRIMARY_LIGHT',
    CHATKIT_ACTIONS_RECORD: 'ACCEPT_CHATKIT_ACTIONS_PRIMARY_LIGHT',
    CHATKIT_RETRY_RECORD: 'ACCEPT_CHATKIT_RETRY_PRIMARY_LIGHT',
    STORED_REFUSAL_RECORD: 'ACCEPT_STORED_REFUSAL_PRIMARY_LIGHT',
    TYPED_HISTORY_RECORD: 'ACCEPT_TYPED_HISTORY_PRIMARY_LIGHT',
    TRACK_RECORD: 'ACCEPT_VIDEO_TRACK_PRIMARY_LIGHT',
    CHARACTER_RECORD: 'ACCEPT_VIDEO_CHARACTER_PRIMARY_LIGHT',
    COMPOSER_RECORD: 'ACCEPT_CHATKIT_DICTATION_PRIMARY_LIGHT',
    PAGINATION_RECORD: 'ACCEPT_ASSISTANT_PAGINATION_PRIMARY_LIGHT',
    UPLOAD_RECORD: 'ACCEPT_CHATKIT_UPLOAD_PRIMARY_LIGHT',
    FEEDBACK_RECORD: 'ACCEPT_CHATKIT_FEEDBACK_PRIMARY_LIGHT',
    METEOR_RECORD: 'ACCEPT_EVAL_METEOR_PRIMARY_LIGHT',
    HISTORY_RECORD: 'ACCEPT_HISTORY_ARGUMENTS_PRIMARY_LIGHT',
    SAFETY_RECORD: 'ACCEPT_PROJECT_SAFETY_PRIMARY_LIGHT',
    COSINE_RECORD: 'ACCEPT_EVAL_COSINE_PRIMARY_LIGHT',
    EVAL_RECORD: 'ACCEPT_EVAL_PRIMARY_LIGHT',
    CHATKIT_RECORD: 'ACCEPT_CHATKIT_PRIMARY_LIGHT',
}

# The registration migration packed the original duplex transcript. All
# successors inherit it while the first three Live formats retained raw text.
PACKED_DUPLEX_RECORDS = REUSE_FORMAT.keys() - {
    RECORD_FORMAT, BETA_RECORD_FORMAT, AGENT_RECORD_FORMAT,
}
# These formats keep the compressed predecessor history in a separate field.
# Encoding and reconstruction must always select the same envelope.
SEPARATE_HISTORY_RECORDS = (
    CHATKIT_IMAGE_DOMAINS_RETAINED_RECORD,
    REALTIME_CREDENTIAL_RETAINED_RECORD,
    WORD_AUDIO_RETAINED_RECORD,
    CHATKIT_SCOPE_RETAINED_RECORD,
    CHATKIT_STATUS_RETAINED_RECORD,
    EVAL_LABEL_RETAINED_RECORD,
    CHATKIT_IMAGE_DOMAINS_PRIMARY_RECORD,
    REALTIME_CREDENTIAL_PRIMARY_RECORD,
    WORD_AUDIO_PRIMARY_RECORD,
    CHATKIT_SCOPE_PRIMARY_RECORD,
    CHATKIT_STATUS_PRIMARY_RECORD,
    EVAL_LABEL_PRIMARY_RECORD,
    EVAL_RUN_FROZEN_RANGE_RECORD,
    EVAL_RUN_ADMISSION_RECORD,
    EVAL_SCORE_RANGE_RECORD,
    CHAT_MEDIA_SOURCE_RECORD,
    MEDIAWIKI_LAG_RECORD,
    MEDIAWIKI_FULLTEXT_RECORD,
    CHATKIT_ATTACHMENT_PROJECTION_RECORD,
    CHATKIT_THREAD_METADATA_RECORD,
    CHAT_AUDIO_PARTS_RECORD,
    CACHED_BATCH_OUTPUT_RECORD,
    TEXT_PREFILL_HANDOFF_RECORD,
    SPEECH_REQUEST_SAMPLING_RECORD,
    LEGACY_TOOL_HISTORY_RECORD,
    CHAT_TOOL_HISTORY_ERRORS_RECORD,
    SPEECH_WEIGHT_UPLOAD_RECORD,
    FILE_EXPIRATION_RECORD,
    CHATKIT_COMMIT_RECORD,
    AMBIGUOUS_WRITE_RECORD,
    STORE_INITIALIZATION_RECORD,
    RESPONSES_BUDGET_RECORD,
    HOSTED_HISTORY_RECORD,
    CHATKIT_HISTORY_RECORD,
    FRAMING_RECORD,
    ASSET_MEMORY_RECORD, CHATKIT_LIMIT_RECORD,
    CHATKIT_DELEGATION_RECORD, ASYNC_POOL_RECORD,
    MEDIAWIKI_RECORD,
    CHATKIT_ADMISSION_RECORD,
    CHATKIT_QUOTE_RECORD,
    CHATKIT_SCHEMA_RECORD,
    WORKFLOW_PROGRAM_RECORD,
    WORKFLOW_MCP_RECORD, SPEECH_SELECTION_RECORD,
    PROMPT_VOICE_RECORD, WEB_PREVIEW_RECORD, MEDIA_DISCOVERY_RECORD,
    COSINE_RECORD, SAFETY_RECORD, HISTORY_RECORD, METEOR_RECORD, FEEDBACK_RECORD,
    UPLOAD_RECORD, PAGINATION_RECORD, COMPOSER_RECORD, CHARACTER_RECORD,
    TRACK_RECORD, TYPED_HISTORY_RECORD, STORED_REFUSAL_RECORD, CHATKIT_RETRY_RECORD,
    CHATKIT_ACTIONS_RECORD, CHATKIT_BROWSER_RECORD, CHATKIT_GENERATION_RECORD, CHATKIT_WORKFLOW_RECORD,
    CHATKIT_IMAGE_RECORD, CHATKIT_WIDGET_RECORD, SESSION_CONTROL_RECORD, MEDIA_HANDOFF_RECORD,
    VISUAL_ANSWER_RECORD, FRAME_RECORD, EVAL_CANCEL_RECORD, RESPONSE_FAILURE_RECORD, VIDEO_CLIP_RECORD, REGION_RECORD, TOOL_MAP_RECORD, OUTBOUND_SIP_RECORD, TRANSCRIPTION_CREDENTIAL_RECORD, VECTOR_BATCH_RECORD, HOSTED_SKILL_RECORD, VECTOR_FILE_HANDOFF_RECORD, VAULT_NAME_RECORD, VAULT_METADATA_RECORD, METADATA_FILTER_RECORD, CHATKIT_TICKET_RECORD, GRAPHICS_RECORD, VECTOR_EXPIRATION_RECORD, ENVIRONMENT_FILE_PAGE_RECORD, VOICE_DELETION_RECORD, VECTOR_INGESTION_RECORD, STORE_VIEWS_RECORD, COMPLETION_LIMIT_RECORD, PROJECTION_RECORD, PRODUCER_RECORD, OVERLAP_DISCOVERY_RECORD, STREAM_TEXT_RECORD, WEB_PROVIDER_RECORD, BATCH_CANCEL_RECORD, DIAGNOSTIC_OUTPUT_RECORD, UPLOAD_COMPLETION_RECORD, PENDING_BROWSER_RECORD, ASSET_RETRIEVAL_RECORD, CURSOR_PAGE_RECORD, AGENT_TURN_CACHE_RECORD, RECORDING_DOWNLOAD_RECORD, NODE_SDK_RECORD, PROGRAM_SDK_RECORD, COMPACT_MEDIA_RECORD, COMPACT_WINDOW_RECORD, MCP_ERROR_RECORD, CACHE_RETENTION_RECORD, LAYER_RECORD, INTERRUPTED_RETRY_RECORD, GRID_RECORD, FORK_RECORD, CLIENT_SHELL_RECORD, PATCH_RECORD, LOCAL_SHELL_RECORD, APPROVAL_IDS_RECORD, COMPACT_RECORD, PARTS_RECORD, NULL_HISTORY_RECORD,
)
BETA_REVIEWED = {
    'primary': 'e2178b021652317a2d67189b73982edc3a7a1b70c4c2716929a448a5d579f07a',
    'light': '19299d0067ef28685380c4bf080526c2463e5f083ae9868c98bf6c869a92cd0c',
}
METADATA = ('format', 'configuration', 'startup_memory', 'environment', 'reused_business')
# Receipts are canonical profile record bytes including their terminating newline.
REVIEWED = {
    'primary': {
        'previous': '6255bf549874162c3e846206528a706af463f4c5facfffe0d087918e349858a5',
        'selected': 'd10054a6a8dae78f324ec37f510e32761c00568f0957d16927bbea583a587a0f'
    },
    'light': {
        'previous': '5da10f635a7ea8e289de5f114017237fa51dabcb90abadba433c7d5ef0337bf6',
        'selected': '16337b914b6b7a7b4bb476b0185b7dd9340be77eae44253d0c40f52e612aef98'
    }
}


# The SDK ran through this native ingress. The acceptance hash is carried in
# both reviewed profile records. An engine capability cannot qualify a gateway.
ACCEPTED_INGRESS = {
    CHATKIT_IMAGE_DOMAINS_RETAINED_ACCEPTANCE:
        '0765a76cd105607ce019d6c8b335705d8e5ab33473f2bfb6f8233c1c0df72f91',
    REALTIME_CREDENTIAL_RETAINED_ACCEPTANCE:
        '0765a76cd105607ce019d6c8b335705d8e5ab33473f2bfb6f8233c1c0df72f91',
    WORD_AUDIO_RETAINED_ACCEPTANCE:
        '0765a76cd105607ce019d6c8b335705d8e5ab33473f2bfb6f8233c1c0df72f91',
    CHATKIT_SCOPE_RETAINED_ACCEPTANCE:
        '0765a76cd105607ce019d6c8b335705d8e5ab33473f2bfb6f8233c1c0df72f91',
    CHATKIT_STATUS_RETAINED_ACCEPTANCE:
        '0765a76cd105607ce019d6c8b335705d8e5ab33473f2bfb6f8233c1c0df72f91',
    EVAL_LABEL_RETAINED_ACCEPTANCE:
        '0765a76cd105607ce019d6c8b335705d8e5ab33473f2bfb6f8233c1c0df72f91',
    CHATKIT_IMAGE_DOMAINS_PRIMARY_ACCEPTANCE:
        '0765a76cd105607ce019d6c8b335705d8e5ab33473f2bfb6f8233c1c0df72f91',
    REALTIME_CREDENTIAL_PRIMARY_ACCEPTANCE:
        '0765a76cd105607ce019d6c8b335705d8e5ab33473f2bfb6f8233c1c0df72f91',
    WORD_AUDIO_PRIMARY_ACCEPTANCE:
        '0765a76cd105607ce019d6c8b335705d8e5ab33473f2bfb6f8233c1c0df72f91',
    CHATKIT_SCOPE_PRIMARY_ACCEPTANCE:
        '0765a76cd105607ce019d6c8b335705d8e5ab33473f2bfb6f8233c1c0df72f91',
    CHATKIT_STATUS_PRIMARY_ACCEPTANCE:
        '0765a76cd105607ce019d6c8b335705d8e5ab33473f2bfb6f8233c1c0df72f91',
    EVAL_LABEL_PRIMARY_ACCEPTANCE:
        '0765a76cd105607ce019d6c8b335705d8e5ab33473f2bfb6f8233c1c0df72f91',
    EVAL_RUN_FROZEN_RANGE_ACCEPTANCE:
        '0765a76cd105607ce019d6c8b335705d8e5ab33473f2bfb6f8233c1c0df72f91',
    EVAL_RUN_ADMISSION_ACCEPTANCE:
        '0765a76cd105607ce019d6c8b335705d8e5ab33473f2bfb6f8233c1c0df72f91',
    EVAL_SCORE_RANGE_ACCEPTANCE:
        '0765a76cd105607ce019d6c8b335705d8e5ab33473f2bfb6f8233c1c0df72f91',
    CHAT_MEDIA_SOURCE_ACCEPTANCE:
        '0765a76cd105607ce019d6c8b335705d8e5ab33473f2bfb6f8233c1c0df72f91',
    MEDIAWIKI_LAG_ACCEPTANCE:
        '0765a76cd105607ce019d6c8b335705d8e5ab33473f2bfb6f8233c1c0df72f91',
    MEDIAWIKI_FULLTEXT_ACCEPTANCE:
        '0765a76cd105607ce019d6c8b335705d8e5ab33473f2bfb6f8233c1c0df72f91',
    CHATKIT_ATTACHMENT_PROJECTION_ACCEPTANCE:
        '0765a76cd105607ce019d6c8b335705d8e5ab33473f2bfb6f8233c1c0df72f91',
    CHATKIT_THREAD_METADATA_ACCEPTANCE:
        '0765a76cd105607ce019d6c8b335705d8e5ab33473f2bfb6f8233c1c0df72f91',
    CHAT_AUDIO_PARTS_ACCEPTANCE:
        '0765a76cd105607ce019d6c8b335705d8e5ab33473f2bfb6f8233c1c0df72f91',
    CACHED_BATCH_OUTPUT_ACCEPTANCE:
        '0765a76cd105607ce019d6c8b335705d8e5ab33473f2bfb6f8233c1c0df72f91',
    TEXT_PREFILL_HANDOFF_ACCEPTANCE:
        '0765a76cd105607ce019d6c8b335705d8e5ab33473f2bfb6f8233c1c0df72f91',
    SPEECH_REQUEST_SAMPLING_ACCEPTANCE:
        '0765a76cd105607ce019d6c8b335705d8e5ab33473f2bfb6f8233c1c0df72f91',
    LEGACY_TOOL_HISTORY_ACCEPTANCE:
        '0765a76cd105607ce019d6c8b335705d8e5ab33473f2bfb6f8233c1c0df72f91',
    CHAT_TOOL_HISTORY_ERRORS_ACCEPTANCE:
        '0765a76cd105607ce019d6c8b335705d8e5ab33473f2bfb6f8233c1c0df72f91',
    SPEECH_WEIGHT_UPLOAD_ACCEPTANCE:
        '0765a76cd105607ce019d6c8b335705d8e5ab33473f2bfb6f8233c1c0df72f91',
    FILE_EXPIRATION_ACCEPTANCE:
        '0765a76cd105607ce019d6c8b335705d8e5ab33473f2bfb6f8233c1c0df72f91',
    CHATKIT_COMMIT_ACCEPTANCE:
        '0765a76cd105607ce019d6c8b335705d8e5ab33473f2bfb6f8233c1c0df72f91',
    AMBIGUOUS_WRITE_ACCEPTANCE:
        '0765a76cd105607ce019d6c8b335705d8e5ab33473f2bfb6f8233c1c0df72f91',
    STORE_INITIALIZATION_ACCEPTANCE:
        'c871700c744679a2c461cf6c21a56c99f7fbad7d9de169b70957d79f46d4ecad',
    RESPONSES_BUDGET_ACCEPTANCE:
        'c871700c744679a2c461cf6c21a56c99f7fbad7d9de169b70957d79f46d4ecad',
    HOSTED_HISTORY_ACCEPTANCE:
        'c871700c744679a2c461cf6c21a56c99f7fbad7d9de169b70957d79f46d4ecad',
    CHATKIT_HISTORY_ACCEPTANCE:
        'c871700c744679a2c461cf6c21a56c99f7fbad7d9de169b70957d79f46d4ecad',
    FRAMING_ACCEPTANCE:
        'c871700c744679a2c461cf6c21a56c99f7fbad7d9de169b70957d79f46d4ecad',
    ASSET_MEMORY_ACCEPTANCE:
        'c871700c744679a2c461cf6c21a56c99f7fbad7d9de169b70957d79f46d4ecad',
    CHATKIT_LIMIT_ACCEPTANCE:
        'c871700c744679a2c461cf6c21a56c99f7fbad7d9de169b70957d79f46d4ecad',
    CHATKIT_DELEGATION_ACCEPTANCE:
        'c871700c744679a2c461cf6c21a56c99f7fbad7d9de169b70957d79f46d4ecad',
    ASYNC_POOL_ACCEPTANCE:
        'c871700c744679a2c461cf6c21a56c99f7fbad7d9de169b70957d79f46d4ecad',
    MEDIAWIKI_ACCEPTANCE:
        'c871700c744679a2c461cf6c21a56c99f7fbad7d9de169b70957d79f46d4ecad',
    CHATKIT_ADMISSION_ACCEPTANCE:
        'c871700c744679a2c461cf6c21a56c99f7fbad7d9de169b70957d79f46d4ecad',
    CHATKIT_QUOTE_ACCEPTANCE:
        'c871700c744679a2c461cf6c21a56c99f7fbad7d9de169b70957d79f46d4ecad',
    CHATKIT_SCHEMA_ACCEPTANCE:
        'c871700c744679a2c461cf6c21a56c99f7fbad7d9de169b70957d79f46d4ecad',
    WORKFLOW_PROGRAM_ACCEPTANCE:
        'c871700c744679a2c461cf6c21a56c99f7fbad7d9de169b70957d79f46d4ecad',
    WORKFLOW_MCP_ACCEPTANCE:
        'c871700c744679a2c461cf6c21a56c99f7fbad7d9de169b70957d79f46d4ecad',
    SPEECH_SELECTION_ACCEPTANCE:
        'c871700c744679a2c461cf6c21a56c99f7fbad7d9de169b70957d79f46d4ecad',
    '4fb1d2c326bcede603f542e2d97ff397ecfee459293ba9c3a4b7e85e0bb30957':
        'c871700c744679a2c461cf6c21a56c99f7fbad7d9de169b70957d79f46d4ecad',
    'f05c07afece4866833d92709e206ad834cf96cf69f7164fc6dc508a6156c1833':
        'c871700c744679a2c461cf6c21a56c99f7fbad7d9de169b70957d79f46d4ecad',
    '6d627bda7cfc8882670d63859a31751380dfa4fadcd6626dd811ec2bf3d10a3e':
        'c871700c744679a2c461cf6c21a56c99f7fbad7d9de169b70957d79f46d4ecad',
    '0b9655ffb34371e4a19e4b4418568f71ff982da43be30526d5e50ab94a5dae1c':
        'c871700c744679a2c461cf6c21a56c99f7fbad7d9de169b70957d79f46d4ecad',
    'd44f4f99ddfb0158415985c80f7f6ea235a5bb32dd075fe28a9fafaaee830f0a':
        'c871700c744679a2c461cf6c21a56c99f7fbad7d9de169b70957d79f46d4ecad',
    '16f66c7085a2be6b19ed2fd3de9657a66d8d787ebbccaeb33709989b0146f2f0':
        'c871700c744679a2c461cf6c21a56c99f7fbad7d9de169b70957d79f46d4ecad',
    'cb0e31d3b803b5997ecf6af15e6328efc23344ce3912a03fe497e86100accb2a':
        'd64e87f6e4328ef91a7117e770e9ba7ca1d48520987b99f46c0a28d5caac388a',
    'f85783739948f11efac3c9fd6b5049bcfe4e6c5a088a41c4016ea92f0cee1dfe':
        'd64e87f6e4328ef91a7117e770e9ba7ca1d48520987b99f46c0a28d5caac388a',
    '06dd31b55df8ba01e168a06fe53cdd4f2f3a2a41a07027e67328ebac81a279ff':
        'd64e87f6e4328ef91a7117e770e9ba7ca1d48520987b99f46c0a28d5caac388a',
    'fb99e74c5ced18229bdd0c75657aab5a05e24b3a213c0e5842de0978d07f9ebf':
        'd64e87f6e4328ef91a7117e770e9ba7ca1d48520987b99f46c0a28d5caac388a',
    'a4eaa61dc2e5bf03a5bde08f63e58bd279c32344155ae1925e40c8d5538c32bb':
        '184668ecd23f8403484823d04430b684962682a0e08052bf5326a00618c32236',
    'f3f0c2f3427d2a85ab395efaa055f17509f25617dfeb27ed2c43bb0f727111dd':
        '30a468600b931d949722a4fb0df00c4c029da430096cc671f6cb7199e58fc942',
    '131fec204d842af43844d6d3ef57812804de87edb639e8ef3654a9967c09e383':
        '42bda0632fc4416bd7b6425732e59c9daff62ef0c242f11d8ef05b71399d00b4',
    'b2595a253e61069e6cecb02cc156a2b58fe6a2629168edb63060ef793fc30fa9':
        '42bda0632fc4416bd7b6425732e59c9daff62ef0c242f11d8ef05b71399d00b4',
    '73e89eb2f512a19824e4189b3be8aabb6486569a3c2a51ff4e6102bc69d506c5':
        '42bda0632fc4416bd7b6425732e59c9daff62ef0c242f11d8ef05b71399d00b4',
    '98c6b4a756d96ecf5a43eceb9849009c474cc28456c823c6b19fdf8927051fd0':
        '42bda0632fc4416bd7b6425732e59c9daff62ef0c242f11d8ef05b71399d00b4',
    '764ea854c7508d3a927ae2a0825de0667902e1415608bbbbd817fca6a6fc134c':
        '42bda0632fc4416bd7b6425732e59c9daff62ef0c242f11d8ef05b71399d00b4',
    'd82f6ea6394f05685058bbe18a908d99cfab691c4cf4a8f1c77de22b4b2473d2':
        '42bda0632fc4416bd7b6425732e59c9daff62ef0c242f11d8ef05b71399d00b4',
    'f3f591487897fa4ca2c83f3a332511a7d63dc27e41122fa88411e24694406df2':
        '42bda0632fc4416bd7b6425732e59c9daff62ef0c242f11d8ef05b71399d00b4',
    '89df3c594a3d596b0cefff5c4a768880b1601d7cd797c7cda707ee178e0ac5de':
        '42bda0632fc4416bd7b6425732e59c9daff62ef0c242f11d8ef05b71399d00b4',
    '102c6dd5c01a381fded8e9e7cead130d1db0f3974922310ee899bf8b26d32cc4':
        '42bda0632fc4416bd7b6425732e59c9daff62ef0c242f11d8ef05b71399d00b4',
    '0060462885e8850459e0b57dedd42794077439a111d515e1f8a8b63b6dd83d03':
        '42bda0632fc4416bd7b6425732e59c9daff62ef0c242f11d8ef05b71399d00b4',
    '397b739a5dff30dcefb29b31f9c23b55ac0a01cfab6a4d4d735eadfd2b25628b':
        '42bda0632fc4416bd7b6425732e59c9daff62ef0c242f11d8ef05b71399d00b4',
    '08d7afd99efe6f737f920bb26d1bcb0d5aefe9dc7c9ec146e6067a37d15479d5':
        '459616cc405759b4e63fdad35a764e518c600b3e03b73a2dac6d2044db4af69a',
    '7ade6a5bfa94754159613cfd618d2d577964661246a26cc136d21d164b0245e3':
        '459616cc405759b4e63fdad35a764e518c600b3e03b73a2dac6d2044db4af69a',
    '990066fefa85e77f4a4fb2c60b423fbed79a4bd4cf2c7d15af82e19974740066':
        '459616cc405759b4e63fdad35a764e518c600b3e03b73a2dac6d2044db4af69a',
    '7e9b0f72ad14a993d639333f24828e1a019d6bc8deb5dc653dff258c6f21b24c':
        '459616cc405759b4e63fdad35a764e518c600b3e03b73a2dac6d2044db4af69a',
    '2a50afb51ae06ba192f5a6436647c8134240a1386baf0f057aaecaeda3b7e5b9':
        '459616cc405759b4e63fdad35a764e518c600b3e03b73a2dac6d2044db4af69a',
    '17771821d2f993004677cae0b78411fa40c48d38bd30779ba4bf7aad86b2153e':
        '459616cc405759b4e63fdad35a764e518c600b3e03b73a2dac6d2044db4af69a',
    '7c8a7424443530877f0cd7e00ee23d36b6ae9ba223d3ae9013a5a17e86e97073':
        '459616cc405759b4e63fdad35a764e518c600b3e03b73a2dac6d2044db4af69a',
    '861f84a1dd8def20f891459f48da794b0413c897e5fdaebdd267ee72a943fba0':
        '459616cc405759b4e63fdad35a764e518c600b3e03b73a2dac6d2044db4af69a',
    '890e2c15010947b6f579e761ee1cdec4e7e2a5b7727cde41d3ff98ba39901a9a':
        '459616cc405759b4e63fdad35a764e518c600b3e03b73a2dac6d2044db4af69a',
    'fc04e8ac86d0cc216f5b4f0a829cfbf718bf17ba48de8a76023fb2b97b8ae69a':
        'fed4f8761b8766ce50e1e1c146d181b4e6d30043e2d7e7febf9d8c3834fef914',
    '1264fa0869b5c7e63831f49550618208a7c0558b7c2f4102ab89907276231a54':
        '235632a05b9fe2e222239ce436b183b55e0ca0e82711a0c88b827f4ff50e73bf',
    '07d7d6f4f2d3b9bfb63a1b678e9ee9a08541a1e79c9e8ecaab5f3238033e1b7d':
        'd886ac03ea8432eb80a52b271bf6810f2abc5a9d9305acdbc8c2a0d6340e7684',
    'b9b93fbb4ba2d1a1ad7a81b5003807f0a05ed2ca937c41a4821a3189448b6324':
        'd886ac03ea8432eb80a52b271bf6810f2abc5a9d9305acdbc8c2a0d6340e7684',
    '1cfeabca03225efefc7031ac907b67cf4daa6a8f1c9434b0609947d93d5c1a2e':
        'd886ac03ea8432eb80a52b271bf6810f2abc5a9d9305acdbc8c2a0d6340e7684',
    '49aba35cbfe9dc1062385384f2a8ce4734b5c4c5ae3f00e96b01178afec2a95b':
        'a93a47261ea7bd97cf1ffbd119cc374ee11d07740b6ae1c8257cfd8c126ad780',
    'c4567531c43c2b9c531d9cc700d4eeaeeab1348508ede91231e670e85a9e24bb':
        '65f6e9873b92fc68b2911a41ae6f6ab078975d9142e9c54a01da5e1b26632d61',
    '2290b024c2271c4d85716086b1504ee9eb1f425e60199a8b619181e809fdc9ec':
        '65f6e9873b92fc68b2911a41ae6f6ab078975d9142e9c54a01da5e1b26632d61',
    '0fae97bc1684b6ce71276e8f138b59cc6c40038bb2068f81a59282ab0ca1fa95':
        '65f6e9873b92fc68b2911a41ae6f6ab078975d9142e9c54a01da5e1b26632d61',
    '03bef9da9c1653fb39260abd4915e3afee4e4979264b0bc9653d1dfa1cf86592':
        '65f6e9873b92fc68b2911a41ae6f6ab078975d9142e9c54a01da5e1b26632d61',
    '8a9a92c7d7f81e5ed459fbae0bd236f8be3c76ae5212dfcf3469439a0e86d093':
        '65f6e9873b92fc68b2911a41ae6f6ab078975d9142e9c54a01da5e1b26632d61',
    'e36b2d9270d2428765fed0768f669f3aa8bacc998230c865682f8a2d663387c3':
        '65f6e9873b92fc68b2911a41ae6f6ab078975d9142e9c54a01da5e1b26632d61',
    '550175d67a5afaaf7410b829ceddbf67732303847434024f340e6519340ee32a':
        '65f6e9873b92fc68b2911a41ae6f6ab078975d9142e9c54a01da5e1b26632d61',
    'c4137354c407b45b33b7e6eb828a09302fe891ed07bb61ae40f61f163bf02724':
        '65f6e9873b92fc68b2911a41ae6f6ab078975d9142e9c54a01da5e1b26632d61',
    '4ab076ee4cf44ced53cf28f244166e96fe9ca77f72d04b4ec20edc588b0d5ced':
        '65f6e9873b92fc68b2911a41ae6f6ab078975d9142e9c54a01da5e1b26632d61',
    '5e761f97c2a67eeeaba19c3584f2e56ec4fc2dab374296d2f0350418df1fe711':
        '65f6e9873b92fc68b2911a41ae6f6ab078975d9142e9c54a01da5e1b26632d61',
    '2ba26d2cff45edced5130ac36e187b8d0892a284b8560ef821abe9372c82ea42':
        '65f6e9873b92fc68b2911a41ae6f6ab078975d9142e9c54a01da5e1b26632d61',
    '57bc33891ce68177931aa2ebf5c38ff1b9a18a4170b88075e2c53538ea50862c':
        '65f6e9873b92fc68b2911a41ae6f6ab078975d9142e9c54a01da5e1b26632d61',
    'de3b5147ce049e4ca7e1e0ef139bfac29c9d880f5efd13dc4d8077c6ea73f3c0':
        '65f6e9873b92fc68b2911a41ae6f6ab078975d9142e9c54a01da5e1b26632d61',
    '84d333f0df9e2218388af296381fa448a3af9ddd6dad13508d881f49323e685e':
        '65f6e9873b92fc68b2911a41ae6f6ab078975d9142e9c54a01da5e1b26632d61',
    'c2ebf8c338cc5f3993b165d8d8df26e9f6cf1c10c86f690c59f5327c78adb10f':
        '65f6e9873b92fc68b2911a41ae6f6ab078975d9142e9c54a01da5e1b26632d61',
    'd1e76f7b0fcebde0b097423e8344c54a551eb1fae054544968ceb8df429bde17':
        '65f6e9873b92fc68b2911a41ae6f6ab078975d9142e9c54a01da5e1b26632d61',
    '884368197f40b727d1ad3897703d3a7f0a344c11f79617f394d1f6f02bc0f09f':
        '65f6e9873b92fc68b2911a41ae6f6ab078975d9142e9c54a01da5e1b26632d61',
    '8390d912b9bd44d2b430477236b9dbf20c6ddd1b5720db83e0e398c94079e672':
        '7f8dae56d2c441509741fe829ca7b3f82eb5f966dfa326aed427040f978e79cb',
    '152389cb1dabb141407f22525a5425ec82c4d54cb4acbd0bb5d3e9ba769a4a27':
        '7f8dae56d2c441509741fe829ca7b3f82eb5f966dfa326aed427040f978e79cb',
    '9917de3f728c61679fa9a45242468a10f02dbc73f1d0405d689cf8b68888a179':
        '7f8dae56d2c441509741fe829ca7b3f82eb5f966dfa326aed427040f978e79cb',
    '5b0f2cce0ac0fdeeac3d897b029f0c3aa6d7b907adec6407054e32c4628345f9':
        '666d8c5fcef03dfa15ca0ece7c8e952c4f542449d817d357fd0f98adcbf049b8',
    'ba548f84528f29b1b7e755ae1895f79926de8fca3352766702ef4084d44241f9':
        '666d8c5fcef03dfa15ca0ece7c8e952c4f542449d817d357fd0f98adcbf049b8',
    'f564dd1996222e4e60c473c1c253d72fb91696a3f566a43e8d3b6b8a25abba4b':
        '666d8c5fcef03dfa15ca0ece7c8e952c4f542449d817d357fd0f98adcbf049b8',
    '1d6734458a00a8a250270f5dffb914be0ab8de44555f7adab33880ec7b9f1123':
        '666d8c5fcef03dfa15ca0ece7c8e952c4f542449d817d357fd0f98adcbf049b8',
    'bb44d2fe8f26cdf0f8cf3c389e7d13b890b915b25a27e847c306e197d2c0c544':
        '666d8c5fcef03dfa15ca0ece7c8e952c4f542449d817d357fd0f98adcbf049b8',
    'b4f72adfc87c8f0d10df61b53cee9f122e9bc776d1b068343736407d4da67b7c':
        '3eaf3d9781cbd0ea6b7f212e5f6d2682b49a0c3db3a128fa8efd6764b924de87',
    'ff1c5e7deedba25da1f98ae9b9f77bb7f2c8e0377c394948857a8510b49292b5':
        '3eaf3d9781cbd0ea6b7f212e5f6d2682b49a0c3db3a128fa8efd6764b924de87',
    'c988d41f894582cf797cef7a58558cf82e4d3ccdb9ce2d16e5ed64b49e0cb24c':
        '3eaf3d9781cbd0ea6b7f212e5f6d2682b49a0c3db3a128fa8efd6764b924de87',
    'f8cf174d68360146f7671d4aba24bafe54744ce1cea1cbfcf8b4fe8cffa70ecd':
        '3eaf3d9781cbd0ea6b7f212e5f6d2682b49a0c3db3a128fa8efd6764b924de87',
    '9e55d1861f434b4d0c3d7ef37ed25188625a2b659a71586bed396337a4b83ba4':
        '3eaf3d9781cbd0ea6b7f212e5f6d2682b49a0c3db3a128fa8efd6764b924de87',
    '5943cfda1ccef482417efc40e33f7cac49d727eec8e3347aec2a36a1c443c940':
        '3eaf3d9781cbd0ea6b7f212e5f6d2682b49a0c3db3a128fa8efd6764b924de87',
    'e92ebe71f86d0d9e993650fef5f66e2ce9b0c3e59227f191b38f563535384b89':
        '3eaf3d9781cbd0ea6b7f212e5f6d2682b49a0c3db3a128fa8efd6764b924de87',
    '41fe013b5c5bf84c6c9ddb0434e81f6f6d403172beb9ffeda8cf734cab89cdaa':
        '3eaf3d9781cbd0ea6b7f212e5f6d2682b49a0c3db3a128fa8efd6764b924de87',
    '09f823b3e0a2cdb7ed841f66085f1eb3875c050ee80151f4352f2d1782079533':
        '3eaf3d9781cbd0ea6b7f212e5f6d2682b49a0c3db3a128fa8efd6764b924de87',
    '608fc278b963de946a12f658cb749b330686de151472292bf5d23d6f36628502':
        '3fc018c2dcfd69433ddff22ac2b4e99cbba525e72f26d0e56433967f86d92d4a',
    '6b14a6aebbb7e7ab254ebf230440b3bcb79f09dcab616df314bd781c8722816e':
        '47efe94a638420a7e5cd24a6505597e8096545c3279f40ae7dd6298e1efcf8be',
    '3b8c313babf2e7ff4e5c8988c55c6269fcf7f6ec2bf6ca15d797260822255ccd':
        '47efe94a638420a7e5cd24a6505597e8096545c3279f40ae7dd6298e1efcf8be',
    'ff4424db6d0bda8b460b607fb83ac6aba9ce6862b578a2dca8b252b96539f9e9':
        '842072a374fdc040504d96c2a16746772621860237478a4088b1de3b2c10ff65',
    'accd702f7be79eb0f5812abb98bf21caf9a821319f1f1ca825700196d1432eb3':
        '842072a374fdc040504d96c2a16746772621860237478a4088b1de3b2c10ff65',
    '6c06d216990981de14ee2c41023aadc89440610e73e3c7f0ee5cb43dbf4996fd':
        '842072a374fdc040504d96c2a16746772621860237478a4088b1de3b2c10ff65',
    '9b4414892237b10b1e4d6f1720c7636c5de4c26ac97ace169ca8762121e196b3':
        '842072a374fdc040504d96c2a16746772621860237478a4088b1de3b2c10ff65',
    '5c35c82b1e0b5aa927d3b6e3281f5341f5620fdcc6c9c0c228ee1493a726cce4':
        '1efb565263062c11b682bab1905424da4fdb84fc902c87c67bb3a60e2e57c137',
    'dcb959dc77dcbd23b96df4c56d5d3c6a86386a342f4dd8de4cc244e9bb265c0e':
        '69a8c51d99aaaf17574cef5e5d688c808925cf5eeb69d2642125d22480e7174e',
    'b65198bc23c0b545f11ed565601fa9942c8a1ca960d0613a385de251168073e4':
        '69a8c51d99aaaf17574cef5e5d688c808925cf5eeb69d2642125d22480e7174e',
    'b4250176a3bdf3c94fab37921aadf211e9c29edef1da7e83965f8e0aaf8f049e':
        'a1d1070beabbe1b26dce51e4261143ee966ac0ef1a8b9c64e2d745f7af5b9c32',
    'cd0d8ac581bde958758caf1b8dde20c470b3606b5562d73581cce376483d4c41':
        'ac71057cdb01b81bb3f5ba5509fe1f7e16821ac7e385676977bfe7c8be7b9f46',
    '3280676f47c89ff879f88386e7ff954fc91e583d873525e3571eb5c1c12aa237':
        'ac71057cdb01b81bb3f5ba5509fe1f7e16821ac7e385676977bfe7c8be7b9f46',
    '5c530a6c2de1a1af191645ac0b0c51ee1af38ceacfa36bf6f26fa21d5168abb5':
        'ac71057cdb01b81bb3f5ba5509fe1f7e16821ac7e385676977bfe7c8be7b9f46',
    '97196543bab99ad9654f62e9ff56d591580d951abfe54d9336c0b42ada918264':
        'f06eb62270ee8efa305cda7aa7ac6b60780ba790efdb1a545c6bf18861b9a06a',
    '315bf9fd8172b37e40c0ad7de0e9ae46a98db4f2c6d9914a59306032ff43aa44':
        '7b9770f3784c047bce10342b5a085c2b6ca3a231be285f7fae3580fffe60ec36',
    '5429ed3286976393ee139a6a848ed81c8981335c373789bcb0d4a96f059fc6f3':
        '8dcbff0906e72c0109a9b36febe529e92a9708d2c2b5cb8d0c934bc27f453572',
    '7c061333749eeeeb9084b3f020adbdca3703e81470a7d95ea8caf78b11003a7b':
        '8dcbff0906e72c0109a9b36febe529e92a9708d2c2b5cb8d0c934bc27f453572',
    '432ffbbea808303224305fdbc043548f7366d175dd8c8f7bd4657c9091aa43c8':
        'f4ef4776b8db25a9a303234f8497a5595ed6082e850d71ec179717c43a481e15',
    '92a0ac0c3d173820cdb36c1002ed4f46b0063fba3bb5727f655db05f7e827cfe':
        '458b028f02d936beb055a4ffe1d4c6a55bc7766082c039339d3c2b4b05bc6919',
    '82f102fbf86efb6c7a861ae3fb0243f64402988507d8ba4748251f5642d4e433':
        '9e72f5309977c0f7ae4f3e7c192b12029a8ba6a1d845da688fc6b140c66c8f87',
    '1de6946fe64e0d94905bf146bc242b483cb07e9e0a3a83d15b0ab01d94dd57dc':
        'f5ad763378beeec259b3df29aa14a2e39cf7906440a0b6fe5cafb9a61b9b9c37',
    '555452009732e11ab1859f4e4996b23c69669691396be2d943850b40cb55e4f9':
        'a201da20bee226df67d1c7c409c0431b587dfe4b648f09d71ae046d6d6ffc5dc',
    'a2e3011a39b2d9d2cf8d55dbf93e6119b98b06281d2470d5273c1e1f49bdc37c':
        'a201da20bee226df67d1c7c409c0431b587dfe4b648f09d71ae046d6d6ffc5dc',
    'a486fc871b0c8c4b3d46e85d1ad092815836bb0f6f38ad34ad8bc4225d670b70':
        '3e1b8020a0216da9db599b78b3c64ce1d454fd56019df62c6dc5ecfb567b62ed',
    'c4007692ba30e2a42930e73a56b74068fdaa460b869f02a597f86bbf19fe48df':
        '3e1b8020a0216da9db599b78b3c64ce1d454fd56019df62c6dc5ecfb567b62ed',
    '06022952c38de6d1cebc5a77ab9f254877a73c5eae3796f2259df662b911f658':
        '3e1b8020a0216da9db599b78b3c64ce1d454fd56019df62c6dc5ecfb567b62ed',
    '6665a8f7d995806d68572b8c141110538bb689d25c872979a02ddcda5bc8d367':
        '8afa45887db80173df1841d48f11c50a507b6828e861e555018648744a07acb5',
    '3d05f0cc1c99a70f16e4f96291d6e6234a680765facc386c93d59f72ce5a40be':
        '1e71f9b806763a77a7dce8923ed9585f3d678b2105acfbdf9c9fa98be6e16593',
    '26dab53af96b229e3b653e983828f7b4ef3979e4237a564c9518eeffc307dc33':
        '1e71f9b806763a77a7dce8923ed9585f3d678b2105acfbdf9c9fa98be6e16593',
    'f742f4a99411c3f60099d219e1c4959a08c06e9878d34ff9153de1b256a3105c':
        '96449e96cf5401726e47505e3a816dacd18ad2eeb8d4c09114eb54a24a8dddc8',
    '7014bde675707b1bc3a52765ebbacfe2455a6b0be61b1eee7d4a61c3cb36dd5f':
        '4ef57fba3d32d8a213471f7db499a4e097c82b120da4e2a08dd7878a10f71d3b',
    'da34734b772404e09ed8f7ac1c91f08683a712194c27c97a4c8e69f6501e8b88':
        '72e916a3571768d7b256c3c12ff8710333ae03933ebc8d713f9b3f1ff467eec3',
    '0c2bb7554043ff66e2d59113a666b5233ac7a2a52d1042f5c0f2f1d48417ba0b':
        '72e916a3571768d7b256c3c12ff8710333ae03933ebc8d713f9b3f1ff467eec3',
    '29c31bf9ef841fe729d2fc3085888153489d398e40c7508a64a726c5a431d019':
        'b7a1967ba8540dc51ae7187577052bb1273d789d85ed8ab5a2d1cf5b02f21caf',
    '1e744c78e3c8fc9600add6ac99c800ff58c69bb4a6acf1218104fc7bd85205d6':
        'b7a1967ba8540dc51ae7187577052bb1273d789d85ed8ab5a2d1cf5b02f21caf',
}


# The HTTP retry refresh ran the issued engine and Live workers through the
# new ingress. Limit inheritance to the two sealed records in its receipt.
# See docs/evidence/serve-inference-http-errors-20261127/foreground.json.
REFRESHED_INGRESS_RECORDS = {
    (
        'fc04e8ac86d0cc216f5b4f0a829cfbf718bf17ba48de8a76023fb2b97b8ae69a',
        '459616cc405759b4e63fdad35a764e518c600b3e03b73a2dac6d2044db4af69a',
    ): frozenset({
        'a2705073e91a2ba9c217f67369c14145a301c1e21e5a68f04df73691fe695d6e',
        '82f4f873f3f90db5d7853e4bfb8c1c3eaf9e987a28bb7ff98c01b4eecb68592d',
    }),
}


def verify_ingress(live, digest, record_sha256=None):
    accepted = live['acceptance_sha256']
    expected = ACCEPTED_INGRESS.get(accepted)
    refreshed = REFRESHED_INGRESS_RECORDS.get((accepted, digest), ())
    ledger.require(expected is not None and
                   (digest == expected or record_sha256 in refreshed),
                   'installed ingress differs from the qualified Live business route')


def record_hash(value):
    return hashlib.sha256(ledger.canonical(value) + b'\n').hexdigest()


def automation_session():
    return dict(MANAGED_TOOL_SESSION,
                tool_types=[*MANAGED_TOOL_SESSION['tool_types'], 'automations'])


def has_meteor(capabilities):
    evals = capabilities.get('evals')
    metrics = evals.get('text_similarity') if isinstance(evals, dict) else None
    return isinstance(metrics, list) and 'meteor' in metrics


def has_feedback(capabilities):
    chatkit = capabilities.get('chatkit')
    return isinstance(chatkit, dict) and bool({'item_feedback', 'entity_mentions'} & chatkit.keys())


def has_upload_reservations(capabilities):
    chatkit = capabilities.get('chatkit')
    return isinstance(chatkit, dict) and 'two_phase_document_upload' in chatkit


WORKFLOW_MCP = dict(connection_origin='service', transport='http',
                    tool_choice_id='server_label', vault_auth='explicit_credential_id')


def composer_capability(capabilities):
    enabled = capabilities.get('transcriptions', {}).get('configured')
    ledger.require(type(enabled) is bool, 'ASR configuration is missing')
    return dict(UPLOAD_CHATKIT, input_transcribe=dict(operation='input.transcribe', configured=enabled))


def client_shell_capability(previous):
    items = list(previous['output_items'])
    ledger.require('shell' not in previous and 'shell_call' not in items
                   and items.count('apply_patch_call') == 1, 'invalid client shell predecessor')
    items.insert(items.index('apply_patch_call') + 1, 'shell_call')
    return dict(previous, output_items=items, shell={
        'executor': 'client', 'environments': ['local'],
        'automatic_execution': False, 'result_item': 'shell_call_output'})


def client_patch_capability(previous):
    items = list(previous['output_items'])
    ledger.require('apply_patch' not in previous and 'apply_patch_call' not in items
                   and items.count('local_shell_call') == 1, 'invalid patch predecessor')
    items.insert(items.index('local_shell_call') + 1, 'apply_patch_call')
    return dict(previous, output_items=items, apply_patch={
        'executor': 'client', 'automatic_execution': False,
        'operations': ['create_file', 'update_file', 'delete_file'],
        'result_item': 'apply_patch_call_output'})


def local_shell_capability(previous):
    items = list(previous['output_items'])
    ledger.require('local_shell' not in previous and 'local_shell_call' not in items
                   and items.count('custom_tool_call') == 1,
                   'expected an issued Responses declaration before local shell')
    items.insert(items.index('custom_tool_call') + 1, 'local_shell_call')
    return dict(previous, output_items=items, local_shell={
        'executor': 'client', 'automatic_execution': False, 'result_item': 'local_shell_call_output'})


def clipped_file_inputs(previous):
    native = previous['native_video']
    ledger.require('rectangular_clipping' not in native, 'predecessor already declares clipping')
    return dict(previous, native_video=dict(native, rectangular_clipping=CLIP_CAPABILITY))


def region_file_inputs(previous):
    native = previous['native_video']
    ledger.require(native.get('rectangular_clipping') == CLIP_CAPABILITY and
                   'region_clipping' not in native, 'expected the issued rectangle capability')
    region = dict(CLIP_CAPABILITY, encoding='quickdraw-inversion-points',
                  frozen_conversion='q4t.cpu_video_png.v7')
    return dict(previous, native_video=dict(native, region_clipping=region))


def track_grid_file_inputs(previous):
    native = previous['native_video']
    ledger.require(native.get('region_clipping', {}).get('frozen_conversion') == 'q4t.cpu_video_png.v7'
                   and 'track_display_size' not in native, 'expected the issued video region capability')
    return dict(previous, native_video=dict(native, track_display_size={
        'source': 'quicktime-tkhd-fixed16', 'fractional_sampling': 'pixel-center-bilinear16',
        'clips_optional': True, 'frozen_conversion': 'q4t.cpu_video_png.v8'}))


def layer_file_inputs(previous):
    native = previous['native_video']
    ledger.require(native.get('track_display_size', {}).get('frozen_conversion') == 'q4t.cpu_video_png.v8'
                   and 'active_track_composition' not in native, 'expected the issued track grid capability')
    return dict(previous, native_video=dict(native, active_track_composition={
        'graphics_mode': 'copy', 'layer_order': 'lower-in-front', 'alternate_group': 'lowest-enabled-id',
        'timeline': 'movie', 'background': 'black', 'frozen_conversion': 'q4t.cpu_video_png.v9'}))


def graphics_file_inputs(previous):
    native = previous['native_video']
    layers = native['active_track_composition']
    ledger.require(native['codecs'] == ['h264', 'vp8', 'vp9'] and layers == {
        'graphics_mode': 'copy', 'layer_order': 'lower-in-front',
        'alternate_group': 'lowest-enabled-id', 'timeline': 'movie',
        'background': 'black', 'frozen_conversion': 'q4t.cpu_video_png.v9',
    }, 'expected the issued QuickTime layer capability')
    modes = ['copy', 'ditherCopy', 'composition', 'blend', 'transparent',
             'straightAlpha', 'premulWhiteAlpha', 'premulBlackAlpha', 'straightAlphaBlend']
    return dict(previous, native_video=dict(native,
        codecs=[*native['codecs'], 'quicktime-raw-argb'],
        active_track_composition=dict(layers, graphics_modes=modes,
                                      graphics_conversion='q4t.cpu_video_png.v10')))


def valid_multi_agent(capability):
    if type(capability) is not dict:
        return False
    expected = dict(selector='responses_multi_agent=v1', default_max_concurrent_subagents=3,
                    shared_output_budget=True, agent_events=True, actions=['spawn_agent',
                    'interrupt_agent', 'list_agents', 'send_message', 'followup_task', 'wait_agent'])
    if 'output_items' in capability:
        items = capability['output_items']
        if (type(items) is not list or not all(type(i) is str for i in items) or
                sorted(items) != list(MULTI_AGENT_OUTPUT_TYPES)):
            return False
        expected['output_items'] = items
    return ledger.canonical(capability) == ledger.canonical(expected)


def prompt_voice_witness(business, role):
    """Verify the SDK wires, whole PCM, independent ASR and ownership for this role."""
    witness = business.get('prompt_voice')
    declared = business.get('live', {}).get('evidence_sha256', {})
    digest = ledger.digest(witness)
    ledger.require(digest == PROMPT_VOICE_WITNESSES.get(role) and
                   declared.get(PROMPT_VOICE_RECEIPT) == digest,
                   'missing or changed capacity-specific prompt voice business')
    return witness


def scoped_live_witness(value, witnesses, receipt, acceptance, description):
    live = value['business']['live']
    observed = live.get('observation')
    digest = ledger.digest(observed)
    ledger.require(digest == witnesses.get(value['profile']) and
                   live.get('evidence_sha256', {}).get(receipt) == digest and
                   live.get('acceptance_sha256') == acceptance and
                   observed['engine'] == value['identity']['binary_sha256'] and
                   observed['protocol'] == value['identity']['protocol_sha256'] and
                   observed['lease_sha256'] == value['environment']['lease_result_sha256'],
                   f'{description} differs from this capacity')
    return observed


def chatkit_attachment_projection_witness(value):
    return scoped_live_witness(value, CHATKIT_ATTACHMENT_PROJECTION_WITNESSES,
                               CHATKIT_ATTACHMENT_PROJECTION_RECEIPT, CHATKIT_ATTACHMENT_PROJECTION_ACCEPTANCE,
                               'Signed ChatKit user-message attachments and file-only release query')


def chatkit_thread_metadata_witness(value):
    return scoped_live_witness(value, CHATKIT_THREAD_METADATA_WITNESSES,
                               CHATKIT_THREAD_METADATA_RECEIPT, CHATKIT_THREAD_METADATA_ACCEPTANCE,
                               'Signed ChatKit headers and stored thread messages')


def chat_audio_parts_witness(value):
    return scoped_live_witness(value, CHAT_AUDIO_PARTS_WITNESSES,
                               CHAT_AUDIO_PARTS_RECEIPT, CHAT_AUDIO_PARTS_ACCEPTANCE,
                               'Scoped audio ID with segmented text, refusal and streaming continuation')


def cached_batch_output_witness(value):
    return scoped_live_witness(value, CACHED_BATCH_OUTPUT_WITNESSES,
                               CACHED_BATCH_OUTPUT_RECEIPT, CACHED_BATCH_OUTPUT_ACCEPTANCE,
                               'Chat Batch file, ranked probabilities and prompt-cache accounting')


def text_prefill_handoff_witness(value):
    return scoped_live_witness(value, TEXT_PREFILL_HANDOFF_WITNESSES,
                               TEXT_PREFILL_HANDOFF_RECEIPT, TEXT_PREFILL_HANDOFF_ACCEPTANCE,
                               'Public Chat choice probabilities across three prompt-cache paths')


def speech_request_sampling_witness(value):
    return scoped_live_witness(value, SPEECH_REQUEST_SAMPLING_WITNESSES,
                               SPEECH_REQUEST_SAMPLING_RECEIPT, SPEECH_REQUEST_SAMPLING_ACCEPTANCE,
                               'Native speech sampling in two real capacities')


def legacy_tool_history_witness(value):
    return scoped_live_witness(value, LEGACY_TOOL_HISTORY_WITNESSES,
                               LEGACY_TOOL_HISTORY_RECEIPT, LEGACY_TOOL_HISTORY_ACCEPTANCE,
                               'Original legacy and modern Chat fields and default SDK history')


def chat_tool_history_errors_witness(value):
    return scoped_live_witness(value, CHAT_TOOL_HISTORY_ERRORS_WITNESSES,
                               CHAT_TOOL_HISTORY_ERRORS_RECEIPT, CHAT_TOOL_HISTORY_ERRORS_ACCEPTANCE,
                               'Chat error fields, real tool execution and streamed release lookup')


def speech_weight_upload_witness(value):
    return scoped_live_witness(value, SPEECH_WEIGHT_UPLOAD_WITNESSES,
                               SPEECH_WEIGHT_UPLOAD_RECEIPT, SPEECH_WEIGHT_UPLOAD_ACCEPTANCE,
                               'ASR and TTS weight upload headroom and same-process Chat and speech recovery')


def file_expiration_witness(value):
    return scoped_live_witness(value, FILE_EXPIRATION_WITNESSES,
                               FILE_EXPIRATION_RECEIPT, FILE_EXPIRATION_ACCEPTANCE,
                               'Files retention and tenant isolation across both multipart encodings')


def chatkit_commit_witness(value):
    return scoped_live_witness(value, CHATKIT_COMMIT_WITNESSES,
                               CHATKIT_COMMIT_RECEIPT, CHATKIT_COMMIT_ACCEPTANCE,
                               'ChatKit recovery after a thread commit loses its acknowledgement')


def ambiguous_write_witness(value):
    return scoped_live_witness(value, AMBIGUOUS_WRITE_WITNESSES,
                               AMBIGUOUS_WRITE_RECEIPT, AMBIGUOUS_WRITE_ACCEPTANCE,
                               'uncertain writes after durable journal publication')


def store_initialization_witness(value):
    return scoped_live_witness(value, STORE_INITIALIZATION_WITNESSES,
                               STORE_INITIALIZATION_RECEIPT, STORE_INITIALIZATION_ACCEPTANCE,
                               'object storage recovery after a failed first write')


def responses_budget_witness(value):
    return scoped_live_witness(value, RESPONSES_BUDGET_WITNESSES,
                               RESPONSES_BUDGET_RECEIPT, RESPONSES_BUDGET_ACCEPTANCE,
                               'Responses input budget and typed history checks')


def hosted_history_witness(value):
    return scoped_live_witness(value, HOSTED_HISTORY_WITNESSES,
                               HOSTED_HISTORY_RECEIPT, HOSTED_HISTORY_ACCEPTANCE,
                               'hosted tool observations and their stored continuations')


def chatkit_history_witness(value):
    return scoped_live_witness(value, CHATKIT_HISTORY_WITNESSES,
                               CHATKIT_HISTORY_RECEIPT, CHATKIT_HISTORY_ACCEPTANCE,
                               'confirmed ChatKit histories and tool continuations')


def framing_witness(value):
    return scoped_live_witness(value, FRAMING_WITNESSES, FRAMING_RECEIPT,
                               FRAMING_ACCEPTANCE, 'ordinary and refused Responses')


def asset_memory_witness(value):
    return scoped_live_witness(value, ASSET_MEMORY_WITNESSES, ASSET_MEMORY_RECEIPT,
                               ASSET_MEMORY_ACCEPTANCE, 'optional asset memory admission')


def chatkit_limit_witness(value):
    return scoped_live_witness(value, CHATKIT_LIMIT_WITNESSES, CHATKIT_LIMIT_RECEIPT,
                               CHATKIT_LIMIT_ACCEPTANCE, 'ChatKit input and rate limits')


def chatkit_delegation_witness(value):
    return scoped_live_witness(value, CHATKIT_DELEGATION_WITNESSES, CHATKIT_DELEGATION_RECEIPT,
                               CHATKIT_DELEGATION_ACCEPTANCE, 'Signed ChatKit workflow delegation')


def async_pool_witness(value):
    return scoped_live_witness(value, ASYNC_POOL_WITNESSES, ASYNC_POOL_RECEIPT,
                               ASYNC_POOL_ACCEPTANCE, 'Private CUDA async pool')


def async_pool_prior_capabilities(capabilities):
    from tools.serve_service import package
    fields = {'profile', 'scope', 'device_default_changed', 'graph_capture',
              'whole_server_ram_limit'}
    pool = capabilities.get('cuda_async_pool')
    ledger.require(package.supports_async_pool(capabilities) and pool.keys() == fields,
                   'unexpected CUDA async pool scope or enforcement')
    previous = dict(capabilities)
    del previous['cuda_async_pool']
    return previous


# Each label-grader update descends from its own issued executable.
# The retained executable preserves its predecessor's score-range behavior.
EVAL_LABEL_PREDECESSORS = {
    EVAL_LABEL_RETAINED_RECORD: (
        EVAL_LABEL_RETAINED_RECEIPT, EVAL_LABEL_RETAINED_WITNESSES,
        EVAL_LABEL_RETAINED_ACCEPTANCE, EVAL_RUN_ADMISSION_RECORD,
        EVAL_RUN_ADMISSION_RECEIPT, EVAL_RUN_ADMISSION_WITNESSES),
    EVAL_LABEL_PRIMARY_RECORD: (
        EVAL_LABEL_PRIMARY_RECEIPT, EVAL_LABEL_PRIMARY_WITNESSES,
        EVAL_LABEL_PRIMARY_ACCEPTANCE, EVAL_RUN_FROZEN_RANGE_RECORD,
        EVAL_RUN_FROZEN_RANGE_RECEIPT, EVAL_RUN_FROZEN_RANGE_WITNESSES),
}


CHATKIT_STATUS_PREDECESSORS = {
    CHATKIT_STATUS_RETAINED_RECORD: (
        CHATKIT_STATUS_RETAINED_RECEIPT, CHATKIT_STATUS_RETAINED_WITNESSES,
        CHATKIT_STATUS_RETAINED_ACCEPTANCE, EVAL_LABEL_RETAINED_RECORD,
        EVAL_LABEL_RETAINED_RECEIPT, EVAL_LABEL_RETAINED_WITNESSES),
    CHATKIT_STATUS_PRIMARY_RECORD: (
        CHATKIT_STATUS_PRIMARY_RECEIPT, CHATKIT_STATUS_PRIMARY_WITNESSES,
        CHATKIT_STATUS_PRIMARY_ACCEPTANCE, EVAL_LABEL_PRIMARY_RECORD,
        EVAL_LABEL_PRIMARY_RECEIPT, EVAL_LABEL_PRIMARY_WITNESSES),
}


CHATKIT_SCOPE_PREDECESSORS = {
    CHATKIT_SCOPE_RETAINED_RECORD: (
        CHATKIT_SCOPE_RETAINED_RECEIPT, CHATKIT_SCOPE_RETAINED_WITNESSES,
        CHATKIT_SCOPE_RETAINED_ACCEPTANCE, CHATKIT_STATUS_RETAINED_RECORD,
        CHATKIT_STATUS_RETAINED_RECEIPT, CHATKIT_STATUS_RETAINED_WITNESSES),
    CHATKIT_SCOPE_PRIMARY_RECORD: (
        CHATKIT_SCOPE_PRIMARY_RECEIPT, CHATKIT_SCOPE_PRIMARY_WITNESSES,
        CHATKIT_SCOPE_PRIMARY_ACCEPTANCE, CHATKIT_STATUS_PRIMARY_RECORD,
        CHATKIT_STATUS_PRIMARY_RECEIPT, CHATKIT_STATUS_PRIMARY_WITNESSES),
}


WORD_AUDIO_PREDECESSORS = {
    WORD_AUDIO_RETAINED_RECORD: (
        WORD_AUDIO_RETAINED_RECEIPT, WORD_AUDIO_RETAINED_WITNESSES,
        WORD_AUDIO_RETAINED_ACCEPTANCE, CHATKIT_SCOPE_RETAINED_RECORD,
        CHATKIT_SCOPE_RETAINED_RECEIPT, CHATKIT_SCOPE_RETAINED_WITNESSES),
    WORD_AUDIO_PRIMARY_RECORD: (
        WORD_AUDIO_PRIMARY_RECEIPT, WORD_AUDIO_PRIMARY_WITNESSES,
        WORD_AUDIO_PRIMARY_ACCEPTANCE, CHATKIT_SCOPE_PRIMARY_RECORD,
        CHATKIT_SCOPE_PRIMARY_RECEIPT, CHATKIT_SCOPE_PRIMARY_WITNESSES),
}


REALTIME_CREDENTIAL_PREDECESSORS = {
    REALTIME_CREDENTIAL_RETAINED_RECORD: (
        REALTIME_CREDENTIAL_RETAINED_RECEIPT, REALTIME_CREDENTIAL_RETAINED_WITNESSES,
        REALTIME_CREDENTIAL_RETAINED_ACCEPTANCE, WORD_AUDIO_RETAINED_RECORD,
        WORD_AUDIO_RETAINED_RECEIPT, WORD_AUDIO_RETAINED_WITNESSES),
    REALTIME_CREDENTIAL_PRIMARY_RECORD: (
        REALTIME_CREDENTIAL_PRIMARY_RECEIPT, REALTIME_CREDENTIAL_PRIMARY_WITNESSES,
        REALTIME_CREDENTIAL_PRIMARY_ACCEPTANCE, WORD_AUDIO_PRIMARY_RECORD,
        WORD_AUDIO_PRIMARY_RECEIPT, WORD_AUDIO_PRIMARY_WITNESSES),
}


CHATKIT_IMAGE_DOMAINS_PREDECESSORS = {
    CHATKIT_IMAGE_DOMAINS_RETAINED_RECORD: (
        CHATKIT_IMAGE_DOMAINS_RETAINED_RECEIPT, CHATKIT_IMAGE_DOMAINS_RETAINED_WITNESSES,
        CHATKIT_IMAGE_DOMAINS_RETAINED_ACCEPTANCE, REALTIME_CREDENTIAL_RETAINED_RECORD,
        REALTIME_CREDENTIAL_RETAINED_RECEIPT, REALTIME_CREDENTIAL_RETAINED_WITNESSES),
    CHATKIT_IMAGE_DOMAINS_PRIMARY_RECORD: (
        CHATKIT_IMAGE_DOMAINS_PRIMARY_RECEIPT, CHATKIT_IMAGE_DOMAINS_PRIMARY_WITNESSES,
        CHATKIT_IMAGE_DOMAINS_PRIMARY_ACCEPTANCE, REALTIME_CREDENTIAL_PRIMARY_RECORD,
        REALTIME_CREDENTIAL_PRIMARY_RECEIPT, REALTIME_CREDENTIAL_PRIMARY_WITNESSES),
}


SCOPED_BUSINESS_PREDECESSORS = (CHATKIT_IMAGE_DOMAINS_PREDECESSORS |
                                REALTIME_CREDENTIAL_PREDECESSORS |
                                WORD_AUDIO_PREDECESSORS |
                                CHATKIT_SCOPE_PREDECESSORS |
                                CHATKIT_STATUS_PREDECESSORS |
                                EVAL_LABEL_PREDECESSORS)


def chatkit_image_domains_witness(value):
    receipt, witnesses, accepted, *_ = CHATKIT_IMAGE_DOMAINS_PREDECESSORS[value['format']]
    return scoped_live_witness(value, witnesses, receipt, accepted,
                               'ChatKit image domains')


def realtime_credential_witness(value):
    receipt, witnesses, accepted, *_ = REALTIME_CREDENTIAL_PREDECESSORS[value['format']]
    return scoped_live_witness(value, witnesses, receipt, accepted,
                               'Realtime session credentials')


def word_audio_witness(value):
    receipt, witnesses, accepted, *_ = WORD_AUDIO_PREDECESSORS[value['format']]
    return scoped_live_witness(value, witnesses, receipt, accepted,
                               'Word input and audio continuation')


def chatkit_scope_witness(value):
    receipt, witnesses, accepted, *_ = CHATKIT_SCOPE_PREDECESSORS[value['format']]
    return scoped_live_witness(value, witnesses, receipt, accepted,
                               'ChatKit history visibility')


def chatkit_status_witness(value):
    receipt, witnesses, accepted, *_ = CHATKIT_STATUS_PREDECESSORS[value['format']]
    return scoped_live_witness(value, witnesses, receipt, accepted,
                               'ChatKit thread state admission')


def eval_label_witness(value):
    receipt, witnesses, accepted, *_ = EVAL_LABEL_PREDECESSORS[value['format']]
    return scoped_live_witness(value, witnesses, receipt, accepted,
                               'Evals label selection')


def eval_run_frozen_range_witness(value):
    return scoped_live_witness(value, EVAL_RUN_FROZEN_RANGE_WITNESSES,
                               EVAL_RUN_FROZEN_RANGE_RECEIPT, EVAL_RUN_FROZEN_RANGE_ACCEPTANCE,
                               'Durable Evals defaults and bidirectional run recovery')


def eval_run_admission_witness(value):
    return scoped_live_witness(value, EVAL_RUN_ADMISSION_WITNESSES,
                               EVAL_RUN_ADMISSION_RECEIPT, EVAL_RUN_ADMISSION_ACCEPTANCE,
                               'Legacy Evals admission and resumed signed scores')


def eval_score_range_witness(value):
    return scoped_live_witness(value, EVAL_SCORE_RANGE_WITNESSES,
                               EVAL_SCORE_RANGE_RECEIPT, EVAL_SCORE_RANGE_ACCEPTANCE,
                               'Evals score ranges and durable grading across capacities')


def chat_media_source_witness(value):
    return scoped_live_witness(value, CHAT_MEDIA_SOURCE_WITNESSES,
                               CHAT_MEDIA_SOURCE_RECEIPT, CHAT_MEDIA_SOURCE_ACCEPTANCE,
                               'Chat media source fields and stored message pagination')


def mediawiki_lag_witness(value):
    return scoped_live_witness(value, MEDIAWIKI_LAG_WITNESSES,
                               MEDIAWIKI_LAG_RECEIPT, MEDIAWIKI_LAG_ACCEPTANCE,
                               'Wiki replica-lag isolation and source recovery')


def mediawiki_fulltext_witness(value):
    return scoped_live_witness(value, MEDIAWIKI_FULLTEXT_WITNESSES,
                               MEDIAWIKI_FULLTEXT_RECEIPT, MEDIAWIKI_FULLTEXT_ACCEPTANCE,
                               'MediaWiki full-text discovery and opt-in defaults')


def mediawiki_witness(value):
    return scoped_live_witness(value, MEDIAWIKI_WITNESSES, MEDIAWIKI_RECEIPT,
                               MEDIAWIKI_ACCEPTANCE, 'MediaWiki search')


def mediawiki_prior_capabilities(capabilities, *, full_text=False):
    old = {'mwmbl_v2': True}
    if full_text:
        old['mediawiki_opensearch'] = True
    added = 'mediawiki_search' if full_text else 'mediawiki_opensearch'
    expected = {**old, added: True}
    web = capabilities.get('web_search', {})
    responses = capabilities.get('responses', {})
    response_web = responses.get('web_search', {})
    ledger.require(all(ledger.canonical(v.get('optional_providers')) == ledger.canonical(expected)
                       for v in (web, response_web)),
                   'MediaWiki requires matching Chat and Responses provider declarations')
    return dict(capabilities, web_search=dict(web, optional_providers=old),
                responses=dict(responses, web_search=dict(response_web, optional_providers=old)))


def chatkit_admission_witness(value):
    return scoped_live_witness(value, CHATKIT_ADMISSION_WITNESSES, CHATKIT_ADMISSION_RECEIPT,
                               CHATKIT_ADMISSION_ACCEPTANCE, 'ChatKit browser request admission')


def chatkit_quote_witness(value):
    return scoped_live_witness(value, CHATKIT_QUOTE_WITNESSES, CHATKIT_QUOTE_RECEIPT,
                               CHATKIT_QUOTE_ACCEPTANCE, 'ChatKit quoted input and restored history')


def chatkit_schema_witness(value):
    return scoped_live_witness(value, CHATKIT_SCHEMA_WITNESSES, CHATKIT_SCHEMA_RECEIPT,
                               CHATKIT_SCHEMA_ACCEPTANCE, 'registered ChatKit output schema')


def workflow_program_witness(value):
    return scoped_live_witness(value, WORKFLOW_PROGRAM_WITNESSES, WORKFLOW_PROGRAM_RECEIPT,
                               WORKFLOW_PROGRAM_ACCEPTANCE, 'registered application program observation')


def prior_workflow_program_tools(capabilities):
    browser = capabilities.get('chatkit')
    sessions = capabilities.get('agent_sessions')
    types = ['function', 'mcp', 'tool_search', 'web_search', 'automations']
    program = 'programmatic_tool_calling'
    if (type(browser) is not dict or type(sessions) is not dict or
            browser.get('grant_scope') != 'project_user_workflow' or
            sessions.get('tool_types') != types + [program] or
            ledger.canonical(browser.get('workflow_mcp')) != ledger.canonical(WORKFLOW_MCP) or
            ledger.canonical(browser.get('workflow_programmatic_tools')) != ledger.canonical(
                dict(tool_choice_id=program, children=['function', 'mcp']))):
        return None
    older_browser = {key: val for key, val in browser.items() if key != 'workflow_programmatic_tools'}
    return dict(capabilities, chatkit=older_browser, agent_sessions=dict(sessions, tool_types=types))


def workflow_mcp_witness(value):
    return scoped_live_witness(value, WORKFLOW_MCP_WITNESSES, WORKFLOW_MCP_RECEIPT,
                               WORKFLOW_MCP_ACCEPTANCE, 'registered workflow MCP SDK observation')


def speech_selection_witness(value):
    return scoped_live_witness(value, SPEECH_SELECTION_WITNESSES, SPEECH_SELECTION_RECEIPT,
                               SPEECH_SELECTION_ACCEPTANCE, 'configured speech voice SDK observation')


def prior_voice_registration(current):
    from tools.serve_service import package
    expected = dict(audio_sample_enabled=True, prompt_voice_consumption='live',
                    prompt_voice_limit=100, prompt_voice_model=package.NATIVE_TTS_DESIGN['model'],
                    prompt_voice_revision=package.NATIVE_TTS_DESIGN['revision'],
                    prompt_voice_weight_sha256=package.NATIVE_TTS_DESIGN['weight_sha256'])
    ledger.require(current.get('types') == ['audio_sample', 'prompt'] and
                   current.get('prompt_voice_design') is True and
                   all(ledger.canonical(current.get(k)) == ledger.canonical(v)
                       for k, v in expected.items()),
                   'incomplete prompt voice declaration')
    prior = {k: v for k, v in current.items() if k not in expected}
    return dict(prior, types=['audio_sample'], prompt_voice_design=False)


def format_for(capabilities, evidence=None):
    registration = capabilities.get('voice_registration', {})
    ledger.require(type(registration) is dict, 'invalid voice registration declaration')
    browser = capabilities.get('chatkit', {})
    sessions = capabilities.get('agent_sessions')
    types = sessions.get('tool_types') if isinstance(sessions, dict) else None
    for record, lineage in SCOPED_BUSINESS_PREDECESSORS.items():
        receipt, witnesses, _, parent, parent_receipt, parent_witnesses = lineage
        if receipt in (evidence or {}):
            previous = dict(evidence)
            measured = previous.pop(receipt)
            same_role = any(measured == digest and
                            previous.get(parent_receipt) == parent_witnesses[role]
                            for role, digest in witnesses.items())
            ledger.require(same_role and format_for(capabilities, previous) == parent,
                           'business updates need their measured predecessor capacity')
            return record
    if EVAL_RUN_FROZEN_RANGE_RECEIPT in (evidence or {}):
        previous = dict(evidence)
        measured = previous.pop(EVAL_RUN_FROZEN_RANGE_RECEIPT)
        same_role = any(measured == digest and
                        previous.get(EVAL_RUN_ADMISSION_RECEIPT) == EVAL_RUN_ADMISSION_WITNESSES[role]
                        for role, digest in EVAL_RUN_FROZEN_RANGE_WITNESSES.items())
        ledger.require(same_role and format_for(capabilities, previous) == EVAL_RUN_ADMISSION_RECORD,
                       'Durable Evals defaults and bidirectional run recovery requires the measured predecessor capacity')
        return EVAL_RUN_FROZEN_RANGE_RECORD
    if EVAL_RUN_ADMISSION_RECEIPT in (evidence or {}):
        previous = dict(evidence)
        measured = previous.pop(EVAL_RUN_ADMISSION_RECEIPT)
        same_role = any(measured == digest and
                        previous.get(EVAL_SCORE_RANGE_RECEIPT) == EVAL_SCORE_RANGE_WITNESSES[role]
                        for role, digest in EVAL_RUN_ADMISSION_WITNESSES.items())
        ledger.require(same_role and format_for(capabilities, previous) == EVAL_SCORE_RANGE_RECORD,
                       'Legacy Evals admission and resumed signed scores requires the measured predecessor capacity')
        return EVAL_RUN_ADMISSION_RECORD
    if EVAL_SCORE_RANGE_RECEIPT in (evidence or {}):
        previous = dict(evidence)
        measured = previous.pop(EVAL_SCORE_RANGE_RECEIPT)
        same_role = any(measured == digest and
                        previous.get(CHAT_MEDIA_SOURCE_RECEIPT) == CHAT_MEDIA_SOURCE_WITNESSES[role]
                        for role, digest in EVAL_SCORE_RANGE_WITNESSES.items())
        ledger.require(same_role and format_for(capabilities, previous) == CHAT_MEDIA_SOURCE_RECORD,
                       'Evals qualification requires the measured predecessor capacity')
        return EVAL_SCORE_RANGE_RECORD
    if CHAT_MEDIA_SOURCE_RECEIPT in (evidence or {}):
        previous = dict(evidence)
        measured = previous.pop(CHAT_MEDIA_SOURCE_RECEIPT)
        same_role = any(measured == digest and
                        previous.get(MEDIAWIKI_LAG_RECEIPT) == MEDIAWIKI_LAG_WITNESSES[role]
                        for role, digest in CHAT_MEDIA_SOURCE_WITNESSES.items())
        ledger.require(same_role and format_for(capabilities, previous) == MEDIAWIKI_LAG_RECORD,
                       'Chat media qualification requires the measured predecessor capacity')
        return CHAT_MEDIA_SOURCE_RECORD
    if MEDIAWIKI_LAG_RECEIPT in (evidence or {}):
        previous = dict(evidence)
        measured = previous.pop(MEDIAWIKI_LAG_RECEIPT)
        same_role = any(measured == digest and
                        previous.get(MEDIAWIKI_FULLTEXT_RECEIPT) == MEDIAWIKI_FULLTEXT_WITNESSES[role]
                        for role, digest in MEDIAWIKI_LAG_WITNESSES.items())
        ledger.require(same_role and format_for(capabilities, previous) == MEDIAWIKI_FULLTEXT_RECORD,
                       'replica lag qualification requires the measured full-text capacity')
        return MEDIAWIKI_LAG_RECORD
    if MEDIAWIKI_FULLTEXT_RECEIPT in (evidence or {}):
        previous = dict(evidence)
        measured = previous.pop(MEDIAWIKI_FULLTEXT_RECEIPT)
        same_role = any(measured == digest and
                        previous.get(CHATKIT_ATTACHMENT_PROJECTION_RECEIPT) ==
                        CHATKIT_ATTACHMENT_PROJECTION_WITNESSES[role]
                        for role, digest in MEDIAWIKI_FULLTEXT_WITNESSES.items())
        prior = mediawiki_prior_capabilities(capabilities, full_text=True)
        ledger.require(same_role and format_for(prior, previous) == CHATKIT_ATTACHMENT_PROJECTION_RECORD,
                       'full-text search requires the measured preceding capacity')
        return MEDIAWIKI_FULLTEXT_RECORD
    for receipt, witnesses, prior_receipt, prior_witnesses, prior_format, record in (
            (CHATKIT_ATTACHMENT_PROJECTION_RECEIPT, CHATKIT_ATTACHMENT_PROJECTION_WITNESSES, CHATKIT_THREAD_METADATA_RECEIPT,
             CHATKIT_THREAD_METADATA_WITNESSES, CHATKIT_THREAD_METADATA_RECORD, CHATKIT_ATTACHMENT_PROJECTION_RECORD),
            (CHATKIT_THREAD_METADATA_RECEIPT, CHATKIT_THREAD_METADATA_WITNESSES, CHAT_AUDIO_PARTS_RECEIPT,
             CHAT_AUDIO_PARTS_WITNESSES, CHAT_AUDIO_PARTS_RECORD, CHATKIT_THREAD_METADATA_RECORD),
            (CHAT_AUDIO_PARTS_RECEIPT, CHAT_AUDIO_PARTS_WITNESSES, CACHED_BATCH_OUTPUT_RECEIPT,
             CACHED_BATCH_OUTPUT_WITNESSES, CACHED_BATCH_OUTPUT_RECORD, CHAT_AUDIO_PARTS_RECORD),
            (CACHED_BATCH_OUTPUT_RECEIPT, CACHED_BATCH_OUTPUT_WITNESSES, TEXT_PREFILL_HANDOFF_RECEIPT,
             TEXT_PREFILL_HANDOFF_WITNESSES, TEXT_PREFILL_HANDOFF_RECORD, CACHED_BATCH_OUTPUT_RECORD),
            (TEXT_PREFILL_HANDOFF_RECEIPT, TEXT_PREFILL_HANDOFF_WITNESSES, SPEECH_REQUEST_SAMPLING_RECEIPT,
             SPEECH_REQUEST_SAMPLING_WITNESSES, SPEECH_REQUEST_SAMPLING_RECORD, TEXT_PREFILL_HANDOFF_RECORD),
            (SPEECH_REQUEST_SAMPLING_RECEIPT, SPEECH_REQUEST_SAMPLING_WITNESSES, LEGACY_TOOL_HISTORY_RECEIPT,
             LEGACY_TOOL_HISTORY_WITNESSES, LEGACY_TOOL_HISTORY_RECORD, SPEECH_REQUEST_SAMPLING_RECORD),
            (LEGACY_TOOL_HISTORY_RECEIPT, LEGACY_TOOL_HISTORY_WITNESSES, CHAT_TOOL_HISTORY_ERRORS_RECEIPT,
             CHAT_TOOL_HISTORY_ERRORS_WITNESSES, CHAT_TOOL_HISTORY_ERRORS_RECORD, LEGACY_TOOL_HISTORY_RECORD),
            (CHAT_TOOL_HISTORY_ERRORS_RECEIPT, CHAT_TOOL_HISTORY_ERRORS_WITNESSES, SPEECH_WEIGHT_UPLOAD_RECEIPT,
             SPEECH_WEIGHT_UPLOAD_WITNESSES, SPEECH_WEIGHT_UPLOAD_RECORD, CHAT_TOOL_HISTORY_ERRORS_RECORD),
            (SPEECH_WEIGHT_UPLOAD_RECEIPT, SPEECH_WEIGHT_UPLOAD_WITNESSES, FILE_EXPIRATION_RECEIPT,
             FILE_EXPIRATION_WITNESSES, FILE_EXPIRATION_RECORD, SPEECH_WEIGHT_UPLOAD_RECORD),
            (FILE_EXPIRATION_RECEIPT, FILE_EXPIRATION_WITNESSES, CHATKIT_COMMIT_RECEIPT,
             CHATKIT_COMMIT_WITNESSES, CHATKIT_COMMIT_RECORD, FILE_EXPIRATION_RECORD),
            (CHATKIT_COMMIT_RECEIPT, CHATKIT_COMMIT_WITNESSES, AMBIGUOUS_WRITE_RECEIPT,
             AMBIGUOUS_WRITE_WITNESSES, AMBIGUOUS_WRITE_RECORD, CHATKIT_COMMIT_RECORD),
            (AMBIGUOUS_WRITE_RECEIPT, AMBIGUOUS_WRITE_WITNESSES, STORE_INITIALIZATION_RECEIPT,
             STORE_INITIALIZATION_WITNESSES, STORE_INITIALIZATION_RECORD, AMBIGUOUS_WRITE_RECORD),
            (STORE_INITIALIZATION_RECEIPT, STORE_INITIALIZATION_WITNESSES, RESPONSES_BUDGET_RECEIPT,
             RESPONSES_BUDGET_WITNESSES, RESPONSES_BUDGET_RECORD, STORE_INITIALIZATION_RECORD),
            (RESPONSES_BUDGET_RECEIPT, RESPONSES_BUDGET_WITNESSES, HOSTED_HISTORY_RECEIPT,
             HOSTED_HISTORY_WITNESSES, HOSTED_HISTORY_RECORD, RESPONSES_BUDGET_RECORD),
            (HOSTED_HISTORY_RECEIPT, HOSTED_HISTORY_WITNESSES, CHATKIT_HISTORY_RECEIPT,
             CHATKIT_HISTORY_WITNESSES, CHATKIT_HISTORY_RECORD, HOSTED_HISTORY_RECORD),
            (CHATKIT_HISTORY_RECEIPT, CHATKIT_HISTORY_WITNESSES, FRAMING_RECEIPT,
             FRAMING_WITNESSES, FRAMING_RECORD, CHATKIT_HISTORY_RECORD),
            (FRAMING_RECEIPT, FRAMING_WITNESSES, ASSET_MEMORY_RECEIPT,
             ASSET_MEMORY_WITNESSES, ASSET_MEMORY_RECORD, FRAMING_RECORD),
            (ASSET_MEMORY_RECEIPT, ASSET_MEMORY_WITNESSES, CHATKIT_LIMIT_RECEIPT,
             CHATKIT_LIMIT_WITNESSES, CHATKIT_LIMIT_RECORD, ASSET_MEMORY_RECORD)):
        if receipt in (evidence or {}):
            previous = dict(evidence)
            measured = previous.pop(receipt)
            same_role = any(measured == digest and
                            previous.get(prior_receipt) == prior_witnesses[role]
                            for role, digest in witnesses.items())
            ledger.require(same_role and format_for(capabilities, previous) == prior_format,
                           'qualification requires the preceding capacity and its history')
            return record
    if CHATKIT_LIMIT_RECEIPT in (evidence or {}):
        previous = dict(evidence)
        measured = previous.pop(CHATKIT_LIMIT_RECEIPT)
        same_role = any(measured == expected and
                        previous.get(CHATKIT_DELEGATION_RECEIPT) == CHATKIT_DELEGATION_WITNESSES[role]
                        for role, expected in CHATKIT_LIMIT_WITNESSES.items())
        ledger.require(same_role and format_for(capabilities, previous) == CHATKIT_DELEGATION_RECORD,
                       'ChatKit limit recovery requires its registered workflow and capacity')
        return CHATKIT_LIMIT_RECORD
    if CHATKIT_DELEGATION_RECEIPT in (evidence or {}):
        previous = dict(evidence)
        digest = previous.pop(CHATKIT_DELEGATION_RECEIPT)
        same_role = any(digest == witness and previous.get(ASYNC_POOL_RECEIPT) == ASYNC_POOL_WITNESSES[role]
                        for role, witness in CHATKIT_DELEGATION_WITNESSES.items())
        ledger.require(same_role and format_for(capabilities, previous) == ASYNC_POOL_RECORD,
                       'signed ChatKit workflow requires its issued capacity and allocator history')
        return CHATKIT_DELEGATION_RECORD
    if 'cuda_async_pool' in capabilities or ASYNC_POOL_RECEIPT in (evidence or {}):
        previous = dict(evidence or {})
        digest = previous.pop(ASYNC_POOL_RECEIPT, None)
        same_role = any(digest == expected and
                        previous.get(MEDIAWIKI_RECEIPT) == MEDIAWIKI_WITNESSES[role]
                        for role, expected in ASYNC_POOL_WITNESSES.items())
        prior = async_pool_prior_capabilities(capabilities)
        ledger.require(same_role and format_for(prior, previous) == MEDIAWIKI_RECORD,
                       'CUDA async pool requires the original capacity and service history')
        return ASYNC_POOL_RECORD
    if MEDIAWIKI_RECEIPT in (evidence or {}):
        previous = dict(evidence)
        digest = previous.pop(MEDIAWIKI_RECEIPT)
        same_role = any(digest == expected and
                        previous.get(CHATKIT_ADMISSION_RECEIPT) == CHATKIT_ADMISSION_WITNESSES[role]
                        for role, expected in MEDIAWIKI_WITNESSES.items())
        prior = mediawiki_prior_capabilities(capabilities)
        ledger.require(same_role and format_for(prior, previous) == CHATKIT_ADMISSION_RECORD,
                       'MediaWiki qualification requires its original capacity and browser history')
        return MEDIAWIKI_RECORD
    if CHATKIT_ADMISSION_RECEIPT in (evidence or {}):
        previous = dict(evidence)
        digest = previous.pop(CHATKIT_ADMISSION_RECEIPT)
        same_role = any(digest == expected and
                        previous.get(CHATKIT_QUOTE_RECEIPT) == CHATKIT_QUOTE_WITNESSES[role]
                        for role, expected in CHATKIT_ADMISSION_WITNESSES.items())
        ledger.require(same_role and format_for(capabilities, previous) == CHATKIT_QUOTE_RECORD,
                       'browser request qualification requires its original role and quote history')
        return CHATKIT_ADMISSION_RECORD
    if CHATKIT_QUOTE_RECEIPT in (evidence or {}):
        prior = dict(evidence)
        witness = prior.pop(CHATKIT_QUOTE_RECEIPT)
        same_role = any(witness == expected and
                        prior.get(CHATKIT_SCHEMA_RECEIPT) == CHATKIT_SCHEMA_WITNESSES[role]
                        for role, expected in CHATKIT_QUOTE_WITNESSES.items())
        ledger.require(same_role and format_for(capabilities, prior) == CHATKIT_SCHEMA_RECORD,
                       'quoted browser input requires the same role and its schema qualification')
        return CHATKIT_QUOTE_RECORD
    if CHATKIT_SCHEMA_RECEIPT in (evidence or {}):
        previous = dict(evidence)
        witness = previous.pop(CHATKIT_SCHEMA_RECEIPT)
        ledger.require(witness in CHATKIT_SCHEMA_WITNESSES.values() and
                       format_for(capabilities, previous) == WORKFLOW_PROGRAM_RECORD,
                       'ChatKit output schemas require their tested role and prior program receipt')
        return CHATKIT_SCHEMA_RECORD
    if ((isinstance(browser, dict) and 'workflow_programmatic_tools' in browser) or
            (isinstance(types, list) and 'programmatic_tool_calling' in types) or
            WORKFLOW_PROGRAM_RECEIPT in (evidence or {})):
        receipts = dict(evidence or {})
        observed = receipts.pop(WORKFLOW_PROGRAM_RECEIPT, None)
        earlier = prior_workflow_program_tools(capabilities)
        ledger.require(earlier is not None and observed in WORKFLOW_PROGRAM_WITNESSES.values()
                       and format_for(earlier, receipts) == WORKFLOW_MCP_RECORD,
                       'registered programs require their observed roles and issued MCP predecessor')
        return WORKFLOW_PROGRAM_RECORD
    declared_mcp = isinstance(browser, dict) and 'workflow_mcp' in browser
    if declared_mcp or WORKFLOW_MCP_RECEIPT in (evidence or {}):
        ledger.require(type(browser) is dict, 'invalid registered workflow MCP capability')
        previous = dict(evidence or {})
        witness = previous.pop(WORKFLOW_MCP_RECEIPT, None)
        prior = dict(browser)
        transport = prior.pop('workflow_mcp', None)
        ledger.require(witness in WORKFLOW_MCP_WITNESSES.values() and
                       ledger.canonical(transport) == ledger.canonical(WORKFLOW_MCP) and
                       format_for(dict(capabilities, chatkit=prior), previous) == SPEECH_SELECTION_RECORD,
                       'registered workflow MCP needs its issued predecessor and tested server transport')
        return WORKFLOW_MCP_RECORD
    if SPEECH_SELECTION_RECEIPT in (evidence or {}):
        previous = dict(evidence)
        witness = previous.pop(SPEECH_SELECTION_RECEIPT)
        ledger.require(witness in SPEECH_SELECTION_WITNESSES.values() and
                       format_for(capabilities, previous) == PROMPT_VOICE_RECORD,
                       'configured speech voices need a witnessed prompt voice predecessor')
        return SPEECH_SELECTION_RECORD
    if registration.get('prompt_voice_design') or PROMPT_VOICE_RECEIPT in (evidence or {}):
        previous = dict(evidence or {})
        witness = previous.pop(PROMPT_VOICE_RECEIPT, None)
        prior = prior_voice_registration(registration)
        ledger.require(witness in PROMPT_VOICE_WITNESSES.values() and
                       format_for(dict(capabilities, voice_registration=prior), previous)
                       == WEB_PREVIEW_RECORD, 'prompt voice needs its witnessed issued predecessor')
        return PROMPT_VOICE_RECORD
    for receipt, record, predecessor in (
            (WEB_PREVIEW_RECEIPT, WEB_PREVIEW_RECORD, MEDIA_DISCOVERY_RECORD),
            (MEDIA_DISCOVERY_RECEIPT, MEDIA_DISCOVERY_RECORD, OUTBOUND_SIP_RECORD)):
        if receipt in (evidence or {}):
            previous = dict(evidence)
            digest = previous.pop(receipt)
            ledger.require(isinstance(digest, str) and ledger.HASH.fullmatch(digest)
                           and format_for(capabilities, previous) == predecessor,
                           'qualification requires its reviewed predecessor')
            return record
    live = capabilities.get('live', {})
    if ('sip_outbound' in live or 'sip_inbound_trunks' in live or
            OUTBOUND_SIP_RECEIPT in (evidence or {})):
        previous = dict(live)
        prior = dict(evidence or {})
        handoff = prior.pop(OUTBOUND_SIP_RECEIPT, None)
        ledger.require(previous.pop('sip_outbound', None) == OUTBOUND_SIP_CAPABILITY
                       and previous.pop('sip_inbound_trunks', None) == 'configured_file'
                       and isinstance(handoff, str) and ledger.HASH.fullmatch(handoff)
                       and format_for(dict(capabilities, live=previous), prior) == TRANSCRIPTION_CREDENTIAL_RECORD,
                       'outgoing SIP requires both the qualified carrier and issued credential history')
        return OUTBOUND_SIP_RECORD
    if 'video_characters' in capabilities:
        prior = dict(capabilities)
        character = prior.pop('video_characters')
        ledger.require(ledger.canonical(character) == ledger.canonical(CHARACTER_CAPABILITY)
                       and CHARACTER_RECEIPT in (evidence or {})
                       and format_for(prior, evidence) == COMPOSER_RECORD,
                       'character qualification requires a verified reference and the issued dictation handoff')
        if TRANSCRIPTION_CREDENTIAL_RECEIPT in evidence:
            prior = dict(evidence)
            handoff = prior.pop(TRANSCRIPTION_CREDENTIAL_RECEIPT)
            ledger.require(isinstance(handoff, str) and ledger.HASH.fullmatch(handoff)
                           and format_for(capabilities, prior) == VECTOR_BATCH_RECORD,
                           'transcription credential qualification requires the issued vector batch history')
            return TRANSCRIPTION_CREDENTIAL_RECORD
        if VECTOR_BATCH_RECEIPT in evidence:
            prior = dict(evidence)
            handoff = prior.pop(VECTOR_BATCH_RECEIPT)
            ledger.require(isinstance(handoff, str) and ledger.HASH.fullmatch(handoff)
                           and format_for(capabilities, prior) == HOSTED_SKILL_RECORD,
                           'vector batch qualification requires the issued hosted skill history')
            return VECTOR_BATCH_RECORD
        if HOSTED_SKILL_RECEIPT in evidence:
            prior = dict(evidence)
            handoff = prior.pop(HOSTED_SKILL_RECEIPT)
            ledger.require(isinstance(handoff, str) and ledger.HASH.fullmatch(handoff)
                           and format_for(capabilities, prior) == VECTOR_FILE_HANDOFF_RECORD,
                           'hosted skill qualification requires the issued vector file history')
            return HOSTED_SKILL_RECORD
        if VECTOR_FILE_HANDOFF_RECEIPT in evidence:
            prior = dict(evidence)
            handoff = prior.pop(VECTOR_FILE_HANDOFF_RECEIPT)
            ledger.require(isinstance(handoff, str) and ledger.HASH.fullmatch(handoff)
                           and format_for(capabilities, prior) == VAULT_NAME_RECORD,
                           'vector file retrieval requires the issued vault name history')
            return VECTOR_FILE_HANDOFF_RECORD
        if VAULT_NAME_RECEIPT in evidence:
            prior = dict(evidence)
            handoff = prior.pop(VAULT_NAME_RECEIPT)
            ledger.require(isinstance(handoff, str) and ledger.HASH.fullmatch(handoff)
                           and format_for(capabilities, prior) == VAULT_METADATA_RECORD,
                           'normalized names require the issued vault metadata history')
            return VAULT_NAME_RECORD
        if VAULT_METADATA_RECEIPT in evidence:
            prior = dict(evidence)
            handoff = prior.pop(VAULT_METADATA_RECEIPT)
            ledger.require(isinstance(handoff, str) and ledger.HASH.fullmatch(handoff)
                           and format_for(capabilities, prior) == METADATA_FILTER_RECORD,
                           'vault metadata handoff requires the issued metadata filters')
            return VAULT_METADATA_RECORD
        if METADATA_FILTER_RECEIPT in evidence:
            prior = dict(evidence)
            handoff = prior.pop(METADATA_FILTER_RECEIPT)
            ledger.require(isinstance(handoff, str) and ledger.HASH.fullmatch(handoff)
                           and format_for(capabilities, prior) == CHATKIT_TICKET_RECORD,
                           'metadata filters require the qualified client ticket predecessor')
            return METADATA_FILTER_RECORD
        if CHATKIT_TICKET_RECEIPT in evidence:
            history = dict(evidence)
            handoff = history.pop(CHATKIT_TICKET_RECEIPT)
            ledger.require(isinstance(handoff, str) and ledger.HASH.fullmatch(handoff)
                           and format_for(capabilities, history) == GRAPHICS_RECORD,
                           'browser credential handoff requires the qualified graphics history')
            return CHATKIT_TICKET_RECORD
        if GRAPHICS_RECEIPT in evidence:
            prior = {k: v for k, v in evidence.items() if k != GRAPHICS_RECEIPT}
            ledger.require(format_for(capabilities, prior) == VECTOR_EXPIRATION_RECORD
                           and isinstance(evidence[GRAPHICS_RECEIPT], str)
                           and ledger.HASH.fullmatch(evidence[GRAPHICS_RECEIPT]),
                           'video graphics require the accepted vector expiry profile and observed handoff')
            return GRAPHICS_RECORD
        if VECTOR_EXPIRATION_RECEIPT in evidence:
            prior = {k: v for k, v in evidence.items() if k != VECTOR_EXPIRATION_RECEIPT}
            ledger.require(format_for(capabilities, prior) == ENVIRONMENT_FILE_PAGE_RECORD
                           and isinstance(evidence[VECTOR_EXPIRATION_RECEIPT], str)
                           and ledger.HASH.fullmatch(evidence[VECTOR_EXPIRATION_RECEIPT]),
                           'vector store expiration requires the qualified environment page profile and a hashed observation')
            return VECTOR_EXPIRATION_RECORD
        if ENVIRONMENT_FILE_PAGE_RECEIPT in evidence:
            prior = {k: v for k, v in evidence.items() if k != ENVIRONMENT_FILE_PAGE_RECEIPT}
            ledger.require(format_for(capabilities, prior) == VOICE_DELETION_RECORD
                           and isinstance(evidence[ENVIRONMENT_FILE_PAGE_RECEIPT], str)
                           and ledger.HASH.fullmatch(evidence[ENVIRONMENT_FILE_PAGE_RECEIPT]),
                           'environment file pagination requires the issued voice profile and a hashed wire receipt')
            return ENVIRONMENT_FILE_PAGE_RECORD
        if VOICE_DELETION_RECEIPT in evidence:
            prior = {k: v for k, v in evidence.items() if k != VOICE_DELETION_RECEIPT}
            ledger.require(format_for(capabilities, prior) == VECTOR_INGESTION_RECORD
                           and isinstance(evidence[VOICE_DELETION_RECEIPT], str)
                           and ledger.HASH.fullmatch(evidence[VOICE_DELETION_RECEIPT]),
                           'voice deletion requires the issued vector profile and a hashed wire receipt')
            return VOICE_DELETION_RECORD
        if VECTOR_INGESTION_RECEIPT in evidence:
            prior = {k: v for k, v in evidence.items() if k != VECTOR_INGESTION_RECEIPT}
            ledger.require(format_for(capabilities, prior) == STORE_VIEWS_RECORD
                           and isinstance(evidence[VECTOR_INGESTION_RECEIPT], str)
                           and ledger.HASH.fullmatch(evidence[VECTOR_INGESTION_RECEIPT]),
                           'vector ingestion requires an issued store views record and a hashed receipt')
            return VECTOR_INGESTION_RECORD
        if STORE_VIEWS_RECEIPT in evidence:
            prior = {k: v for k, v in evidence.items() if k != STORE_VIEWS_RECEIPT}
            ledger.require(format_for(capabilities, prior) == COMPLETION_LIMIT_RECORD
                           and isinstance(evidence[STORE_VIEWS_RECEIPT], str)
                           and ledger.HASH.fullmatch(evidence[STORE_VIEWS_RECEIPT]),
                           'store views require an issued completion limit record and a hashed receipt')
            return STORE_VIEWS_RECORD
        if COMPLETION_LIMIT_RECEIPT in evidence:
            prior = {k: v for k, v in evidence.items() if k != COMPLETION_LIMIT_RECEIPT}
            ledger.require(format_for(capabilities, prior) == PROJECTION_RECORD
                           and isinstance(evidence[COMPLETION_LIMIT_RECEIPT], str)
                           and ledger.HASH.fullmatch(evidence[COMPLETION_LIMIT_RECEIPT]),
                           'completion limit qualification requires an issued projection record and a hashed receipt')
            return COMPLETION_LIMIT_RECORD
        if PROJECTION_RECEIPT in evidence:
            prior = {k: v for k, v in evidence.items() if k != PROJECTION_RECEIPT}
            ledger.require(format_for(capabilities, prior) == PRODUCER_RECORD
                           and isinstance(evidence[PROJECTION_RECEIPT], str)
                           and ledger.HASH.fullmatch(evidence[PROJECTION_RECEIPT]),
                           'projection qualification requires an issued producer record and a hashed receipt')
            return PROJECTION_RECORD
        if PRODUCER_RECEIPT in evidence:
            previous = {k:v for k,v in evidence.items() if k != PRODUCER_RECEIPT}
            responses = capabilities.get('responses', {})
            types = responses.get('output_items', [])
            agent = responses.get('multi_agent', {})
            ledger.require(format_for(capabilities, previous) == OVERLAP_DISCOVERY_RECORD
                           and ledger.canonical(capabilities.get('hosted_python')) == ledger.canonical(CODE_CAPABILITY)
                           and responses.get('beta_query_selector') == 'beta=true'
                           and type(types) is list and types.count('code_interpreter_call') == 1
                           and not any(t in types for t in MULTI_AGENT_OUTPUT_TYPES)
                           and valid_multi_agent(agent) and agent.get('output_items') == list(MULTI_AGENT_OUTPUT_TYPES),
                           'producer qualification requires scoped items, the interpreter and the issued overlap profile')
            return PRODUCER_RECORD
        if OVERLAP_DISCOVERY_RECEIPT in evidence:
            previous = {k: v for k, v in evidence.items() if k != OVERLAP_DISCOVERY_RECEIPT}
            transcription = capabilities.get('transcriptions', {})
            ledger.require(format_for(capabilities, previous) == STREAM_TEXT_RECORD
                           and 'overlap-health.wire' in evidence
                           and transcription.get('remaining_native_work') == []
                           and transcription.get('separator', {}).get('configured') is True,
                           'overlap declaration requires the issued stream history and a qualified separator')
            return OVERLAP_DISCOVERY_RECORD
        if STREAM_TEXT_RECEIPT in evidence:
            previous = {k: v for k, v in evidence.items() if k != STREAM_TEXT_RECEIPT}
            ledger.require(format_for(capabilities, previous) == WEB_PROVIDER_RECORD,
                           'stream readers require the issued web and stored Responses profile')
            return STREAM_TEXT_RECORD
        if WEB_PROVIDER_RECEIPT in evidence:
            previous = {k: v for k, v in evidence.items() if k != WEB_PROVIDER_RECEIPT}
            ledger.require(format_for(capabilities, previous) == BATCH_CANCEL_RECORD,
                           'Web provider requires the issued Batch cancellation profile')
            return WEB_PROVIDER_RECORD
        if BATCH_CANCEL_RECEIPT in evidence:
            previous = {k: v for k, v in evidence.items() if k != BATCH_CANCEL_RECEIPT}
            ledger.require(format_for(capabilities, previous) == DIAGNOSTIC_OUTPUT_RECORD,
                           'Batch cancellation requires the issued diagnostics profile')
            return BATCH_CANCEL_RECORD
        if DIAGNOSTIC_OUTPUT_RECEIPT in evidence:
            previous = {k: v for k, v in evidence.items() if k != DIAGNOSTIC_OUTPUT_RECEIPT}
            ledger.require(format_for(capabilities, previous) == UPLOAD_COMPLETION_RECORD,
                           'diagnostic output requires the issued Uploads profile')
            return DIAGNOSTIC_OUTPUT_RECORD
        if UPLOAD_COMPLETION_RECEIPT in evidence:
            previous = {k: v for k, v in evidence.items() if k != UPLOAD_COMPLETION_RECEIPT}
            ledger.require(format_for(capabilities, previous) == PENDING_BROWSER_RECORD,
                           'upload completion handoff requires the issued source profile')
            return UPLOAD_COMPLETION_RECORD
        if PENDING_BROWSER_RECEIPT in evidence:
            previous = {k: v for k, v in evidence.items() if k != PENDING_BROWSER_RECEIPT}
            ledger.require(format_for(capabilities, previous) == ASSET_RETRIEVAL_RECORD,
                           'pending browser handoff needs the issued retrieval profile')
            return PENDING_BROWSER_RECORD
        if ASSET_RETRIEVAL_RECEIPT in evidence:
            previous = {k: v for k, v in evidence.items() if k != ASSET_RETRIEVAL_RECEIPT}
            ledger.require(format_for(capabilities, previous) == CURSOR_PAGE_RECORD,
                           'asset retrieval needs the issued cursor page profile')
            return ASSET_RETRIEVAL_RECORD
        if CURSOR_PAGE_RECEIPT in evidence:
            previous = {k: v for k, v in evidence.items() if k != CURSOR_PAGE_RECEIPT}
            ledger.require(format_for(capabilities, previous) == AGENT_TURN_CACHE_RECORD,
                           'cursor pages need the issued delegated turn profile')
            return CURSOR_PAGE_RECORD
        if AGENT_TURN_CACHE_RECEIPT in evidence:
            previous = {k: v for k, v in evidence.items() if k != AGENT_TURN_CACHE_RECEIPT}
            ledger.require(format_for(capabilities, previous) == RECORDING_DOWNLOAD_RECORD,
                           'delegated turn cache needs the issued recording profile')
            return AGENT_TURN_CACHE_RECORD
        if RECORDING_DOWNLOAD_RECEIPT in evidence:
            previous = {k: v for k, v in evidence.items() if k != RECORDING_DOWNLOAD_RECEIPT}
            ledger.require(format_for(capabilities, previous) == NODE_SDK_RECORD,
                           'recording export needs the issued Node SDK profile')
            return RECORDING_DOWNLOAD_RECORD
        if NODE_SDK_RECEIPT in evidence:
            previous = {k: v for k, v in evidence.items() if k != NODE_SDK_RECEIPT}
            ledger.require(format_for(capabilities, previous) == PROGRAM_SDK_RECORD,
                           'Node SDK qualification requires the issued program SDK profile')
            return NODE_SDK_RECORD
        if PROGRAM_SDK_RECEIPT in evidence:
            previous = {k: v for k, v in evidence.items() if k != PROGRAM_SDK_RECEIPT}
            ledger.require(format_for(capabilities, previous) == COMPACT_MEDIA_RECORD,
                           'SDK reader qualification requires the issued compact media profile')
            return PROGRAM_SDK_RECORD
        if COMPACT_MEDIA_RECEIPT in evidence:
            previous = {k: v for k, v in evidence.items() if k != COMPACT_MEDIA_RECEIPT}
            ledger.require(format_for(capabilities, previous) == MCP_ERROR_RECORD,
                           'compact window qualification requires the issued MCP profile')
            return COMPACT_MEDIA_RECORD
        if COMPACT_WINDOW_RECEIPT in evidence:
            previous = {k: v for k, v in evidence.items() if k != COMPACT_WINDOW_RECEIPT}
            ledger.require(format_for(capabilities, previous) == MCP_ERROR_RECORD,
                           'compact window qualification requires the issued MCP profile')
            return COMPACT_WINDOW_RECORD
        if MCP_ERROR_RECEIPT in evidence:
            previous = {key: digest for key, digest in evidence.items() if key != MCP_ERROR_RECEIPT}
            ledger.require(format_for(capabilities, previous) == CACHE_RETENTION_RECORD,
                           'MCP readers require the issued Responses cache profile')
            return MCP_ERROR_RECORD
        if CACHE_RETENTION_RECEIPT in evidence:
            previous = {k: v for k, v in evidence.items() if k != CACHE_RETENTION_RECEIPT}
            ledger.require(format_for(capabilities, previous) == LAYER_RECORD,
                           'cache retention qualification requires the issued video-layer profile')
            return CACHE_RETENTION_RECORD
        if LAYER_RECEIPT in evidence:
            previous = {k: v for k, v in evidence.items() if k != LAYER_RECEIPT}
            ledger.require(format_for(capabilities, previous) == INTERRUPTED_RETRY_RECORD,
                           'video layers require the issued interrupted retry profile')
            return LAYER_RECORD
        if INTERRUPTED_RETRY_RECEIPT in evidence:
            previous = {k: v for k, v in evidence.items() if k != INTERRUPTED_RETRY_RECEIPT}
            ledger.require(format_for(capabilities, previous) == GRID_RECORD,
                           'interrupted retry qualification requires the issued track-grid record')
            return INTERRUPTED_RETRY_RECORD
        if GRID_RECEIPT in evidence:
            previous = {k: v for k, v in evidence.items() if k != GRID_RECEIPT}
            ledger.require(format_for(capabilities, previous) == FORK_RECORD,
                           'track grid qualification requires the issued program fork record')
            return GRID_RECORD
        if FORK_RECEIPT in evidence:
            previous = {k: v for k, v in evidence.items() if k != FORK_RECEIPT}
            ledger.require(format_for(capabilities, previous) == CLIENT_SHELL_RECORD,
                           'program forks require the released shell predecessor')
            return FORK_RECORD
        if CLIENT_SHELL_RECEIPT in evidence:
            previous = {k: v for k, v in evidence.items() if k != CLIENT_SHELL_RECEIPT}
            ledger.require(format_for(capabilities, previous) == PATCH_RECORD,
                           'client shell handoff requires the issued client patch predecessor')
            return CLIENT_SHELL_RECORD
        if PATCH_RECEIPT in evidence:
            previous = {k: v for k, v in evidence.items() if k != PATCH_RECEIPT}
            ledger.require(format_for(capabilities, previous) == LOCAL_SHELL_RECORD,
                           'patch handoff requires the issued shell predecessor')
            return PATCH_RECORD
        if LOCAL_SHELL_RECEIPT in evidence:
            previous = {k: v for k, v in evidence.items() if k != LOCAL_SHELL_RECEIPT}
            ledger.require(format_for(capabilities, previous) == APPROVAL_IDS_RECORD,
                           'shell handoff requires the qualified approval predecessor')
            return LOCAL_SHELL_RECORD
        if APPROVAL_IDS_RECEIPT in evidence:
            previous = {k: v for k, v in evidence.items() if k != APPROVAL_IDS_RECEIPT}
            ledger.require(format_for(capabilities, previous) == COMPACT_RECORD,
                           'approval handoff requires the accepted conversation predecessor')
            return APPROVAL_IDS_RECORD
        if COMPACT_RECEIPT in evidence:
            previous = {k: v for k, v in evidence.items() if k != COMPACT_RECEIPT}
            ledger.require(format_for(capabilities, previous) == PARTS_RECORD,
                           'compact conversation requires the accepted stored-history predecessor')
            return COMPACT_RECORD
        if PARTS_RECEIPT in evidence:
            previous = {k: v for k, v in evidence.items() if k != PARTS_RECEIPT}
            ledger.require(format_for(capabilities, previous) == NULL_HISTORY_RECORD,
                           'stored parts require their qualified Chat history predecessor')
            return PARTS_RECORD
        if NULL_HISTORY_RECEIPT in evidence:
            previous = {k: v for k, v in evidence.items() if k != NULL_HISTORY_RECEIPT}
            ledger.require(format_for(capabilities, previous) == TOOL_MAP_RECORD,
                           'nullable history requires its reviewed tool-capable predecessor')
            return NULL_HISTORY_RECORD
        if TOOL_MAP_RECEIPT in evidence:
            previous = {k: v for k, v in evidence.items() if k != TOOL_MAP_RECEIPT}
            ledger.require(format_for(capabilities, previous) == REGION_RECORD,
                           'tool dictionary qualification requires the issued region profile')
            return TOOL_MAP_RECORD
        if REGION_RECEIPT in evidence:
            previous = {k: v for k, v in evidence.items() if k != REGION_RECEIPT}
            ledger.require(format_for(capabilities, previous) == VIDEO_CLIP_RECORD,
                           'region qualification requires the issued rectangle handoff')
            return REGION_RECORD
        if VIDEO_CLIP_RECEIPT in evidence:
            previous = {k: v for k, v in evidence.items() if k != VIDEO_CLIP_RECEIPT}
            ledger.require(format_for(capabilities, previous) == RESPONSE_FAILURE_RECORD,
                           'clip qualification requires the issued Responses handoff')
            return VIDEO_CLIP_RECORD
        if RESPONSE_FAILURE_RECEIPT in evidence:
            previous = {k: v for k, v in evidence.items() if k != RESPONSE_FAILURE_RECEIPT}
            ledger.require(format_for(capabilities, previous) == EVAL_CANCEL_RECORD,
                           'failed response qualification requires the issued Evals handoff')
            return RESPONSE_FAILURE_RECORD
        if EVAL_CANCEL_RECEIPT in evidence:
            previous = {k: v for k, v in evidence.items() if k != EVAL_CANCEL_RECEIPT}
            ledger.require(format_for(capabilities, previous) == FRAME_RECORD,
                           'Evals cancellation requires the preceding managed frame qualification')
            return EVAL_CANCEL_RECORD
        if FRAME_RECEIPT in evidence:
            previous = {k: v for k, v in evidence.items() if k != FRAME_RECEIPT}
            ledger.require(format_for(capabilities, previous) == VISUAL_ANSWER_RECORD,
                           'frame qualification requires the issued visual answer handoff')
            return FRAME_RECORD
        if VISUAL_ANSWER_RECEIPT in evidence:
            previous = {k: v for k, v in evidence.items() if k != VISUAL_ANSWER_RECEIPT}
            ledger.require(format_for(capabilities, previous) == MEDIA_HANDOFF_RECORD,
                           'visual qualification requires the issued image and speech handoff')
            return VISUAL_ANSWER_RECORD
        if MEDIA_HANDOFF_RECEIPT in evidence:
            previous = {k: v for k, v in evidence.items() if k != MEDIA_HANDOFF_RECEIPT}
            ledger.require(format_for(capabilities, previous) == SESSION_CONTROL_RECORD,
                           'missing issued session controls for image and speech handoff')
            return MEDIA_HANDOFF_RECORD
        if SESSION_CONTROL_RECEIPT in evidence:
            previous = {k: v for k, v in evidence.items() if k != SESSION_CONTROL_RECEIPT}
            ledger.require(format_for(capabilities, previous) == CHATKIT_WIDGET_RECORD,
                           'missing issued widget qualification for session controls')
            return SESSION_CONTROL_RECORD
        if CHATKIT_WIDGET_RECEIPT in evidence:
            previous = {k: v for k, v in evidence.items() if k != CHATKIT_WIDGET_RECEIPT}
            ledger.require(format_for(capabilities, previous) == CHATKIT_IMAGE_RECORD,
                           'missing issued image qualification for widget handoff')
            return CHATKIT_WIDGET_RECORD
        if CHATKIT_IMAGE_RECEIPT in evidence:
            previous = {k: v for k, v in evidence.items() if k != CHATKIT_IMAGE_RECEIPT}
            ledger.require(format_for(capabilities, previous) == CHATKIT_WORKFLOW_RECORD,
                           'missing issued public workflow handoff for image history')
            return CHATKIT_IMAGE_RECORD
        if CHATKIT_WORKFLOW_RECEIPT in evidence:
            previous = {k: v for k, v in evidence.items() if k != CHATKIT_WORKFLOW_RECEIPT}
            ledger.require(format_for(capabilities, previous) == CHATKIT_GENERATION_RECORD,
                           'missing issued generation handoff for public summaries')
            return CHATKIT_WORKFLOW_RECORD
        if CHATKIT_GENERATION_RECEIPT in evidence:
            ledger.require(all(item in evidence for item in (
                CHATKIT_BROWSER_RECEIPT, CHATKIT_ACTIONS_RECEIPT,
                CHATKIT_RETRY_RECEIPT, STORED_REFUSAL_RECEIPT, TYPED_HISTORY_RECEIPT)),
                'missing predecessor browser generation or tool history evidence')
            return CHATKIT_GENERATION_RECORD
        if CHATKIT_BROWSER_RECEIPT in evidence:
            ledger.require(CHATKIT_ACTIONS_RECEIPT in evidence and CHATKIT_RETRY_RECEIPT in evidence
                           and STORED_REFUSAL_RECEIPT in evidence and TYPED_HISTORY_RECEIPT in evidence,
                           'missing issued form and action qualification')
            return CHATKIT_BROWSER_RECORD
        if CHATKIT_ACTIONS_RECEIPT in evidence:
            ledger.require(CHATKIT_RETRY_RECEIPT in evidence and STORED_REFUSAL_RECEIPT in evidence
                           and TYPED_HISTORY_RECEIPT in evidence, 'missing issued ChatKit retry history')
            return CHATKIT_ACTIONS_RECORD
        if CHATKIT_RETRY_RECEIPT in evidence:
            ledger.require(STORED_REFUSAL_RECEIPT in evidence and TYPED_HISTORY_RECEIPT in evidence,
                           'missing prior stored-message or tool-history evidence')
            return CHATKIT_RETRY_RECORD
        if STORED_REFUSAL_RECEIPT in evidence:
            ledger.require(TYPED_HISTORY_RECEIPT in evidence and TRACK_RECEIPT in evidence,
                           'missing issued typed tool history or selected track evidence')
            return STORED_REFUSAL_RECORD
        if TYPED_HISTORY_RECEIPT in evidence:
            ledger.require(TRACK_RECEIPT in evidence, 'missing issued video track handoff')
            return TYPED_HISTORY_RECORD
        return TRACK_RECORD if TRACK_RECEIPT in evidence else CHARACTER_RECORD
    if 'input_transcribe' in capabilities.get('chatkit', {}):
        prior = dict(capabilities, chatkit=UPLOAD_CHATKIT)
        ledger.require(ledger.canonical(capabilities['chatkit']) == ledger.canonical(composer_capability(capabilities))
                       and PAGINATION_RECEIPT in (evidence or {})
                       and COMPOSER_RECEIPT in evidence and format_for(prior) == UPLOAD_RECORD,
                       'dictation qualification requires its own handoff and the issued pagination evidence')
        return COMPOSER_RECORD
    # The public capability set is unchanged by the cursor repair. Select this
    # record using the observed SDK handoff; validation binds both profiles.
    if PAGINATION_RECEIPT in (evidence or {}):
        ledger.require(format_for(capabilities) == UPLOAD_RECORD,
                       'pagination verification requires the issued upload profile')
        return PAGINATION_RECORD
    if has_upload_reservations(capabilities):
        prior = dict(capabilities, chatkit=FEEDBACK_CHATKIT)
        ledger.require(ledger.canonical(capabilities['chatkit']) == ledger.canonical(UPLOAD_CHATKIT)
                       and format_for(prior) == FEEDBACK_RECORD,
                       'attachment reservations require the complete issued ChatKit contract')
        return UPLOAD_RECORD
    if has_feedback(capabilities):
        ledger.require(ledger.canonical(capabilities['chatkit']) == ledger.canonical(FEEDBACK_CHATKIT)
                       and format_for(dict(capabilities, chatkit=CHATKIT_CAPABILITY)) == METEOR_RECORD,
                       'browser feedback requires the issued evaluation and ChatKit contract')
        return FEEDBACK_RECORD
    if has_meteor(capabilities):
        ledger.require(ledger.canonical(capabilities['evals']) == ledger.canonical(METEOR_EVALS)
                       and format_for(dict(capabilities, evals=COSINE_EVALS)) == HISTORY_RECORD,
                       'METEOR requires the issued metrics and complete tool history')
        return METEOR_RECORD
    tools = capabilities.get('tools', {})
    history = tools.get('history', {})
    if 'non_mapping_text' in history or 'unidentified_arguments' in history:
        prior = dict(capabilities, tools=dict(tools, history=ISSUED_TOOL_HISTORY))
        ledger.require(ledger.canonical(history) == ledger.canonical(REPAIRED_TOOL_HISTORY)
                       and format_for(prior) == SAFETY_RECORD,
                       'tool history requires its complete repair contract and issued predecessor')
        return HISTORY_RECORD
    if 'project_safety' in capabilities:
        prior = dict(capabilities)
        safety = prior.pop('project_safety')
        ledger.require(ledger.canonical(safety) == ledger.canonical(SAFETY_CAPABILITY)
                       and format_for(prior) == COSINE_RECORD,
                       'project safety requires scoped records and the issued Evals profile')
        return SAFETY_RECORD
    if 'eval_embedding_grader' in capabilities:
        prior = dict(capabilities)
        grader = prior.pop('eval_embedding_grader')
        ledger.require(ledger.canonical(grader) == ledger.canonical(COSINE_GRADER)
                       and ledger.canonical(prior.get('evals')) == ledger.canonical(COSINE_EVALS)
                       and prior.get('vector_stores', {}).get('native_embedding_configured') is True,
                       'trained grading requires its exact enabled model and metric')
        prior['evals'] = EVAL_CAPABILITY
        ledger.require(format_for(prior) == EVAL_RECORD, 'missing qualified Evals predecessor')
        return COSINE_RECORD
    if 'evals' in capabilities:
        prior = dict(capabilities)
        selected = prior.pop('evals')
        ledger.require(ledger.canonical(selected) == ledger.canonical(EVAL_CAPABILITY)
                       and format_for(prior) == CHATKIT_RECORD,
                       'invalid Evals capabilities or predecessor')
        return EVAL_RECORD
    if 'chatkit' in capabilities:
        prior = dict(capabilities)
        selected = prior.pop('chatkit')
        ledger.require(ledger.canonical(selected) == ledger.canonical(CHATKIT_CAPABILITY)
                       and format_for(prior) == PREPARATION_RECORD,
                       'invalid ChatKit capability or predecessor')
        return CHATKIT_RECORD
    if 'hosted_environment_preparation' in capabilities:
        prior = dict(capabilities)
        selected = prior.pop('hosted_environment_preparation')
        ledger.require(ledger.canonical(selected) == ledger.canonical(PREPARATION_CAPABILITY)
                       and format_for(prior) == HOSTED_LIFECYCLE_RECORD,
                       'invalid hosted preparation declaration or predecessor')
        return PREPARATION_RECORD
    if 'hosted_environment_lifecycle' in capabilities:
        prior = dict(capabilities)
        selected = prior.pop('hosted_environment_lifecycle')
        ledger.require(ledger.canonical(selected) == ledger.canonical(HOSTED_LIFECYCLE_CAPABILITY)
                       and format_for(prior) == WEBHOOK_RECORD,
                       'invalid hosted workspace declaration or predecessor')
        return HOSTED_LIFECYCLE_RECORD
    if 'webhooks' in capabilities:
        previous = dict(capabilities)
        declaration = previous.pop('webhooks')
        ledger.require(ledger.canonical(declaration) == ledger.canonical(WEBHOOK_CAPABILITY)
                       and format_for(previous) == AUTOMATION_RECORD,
                       'invalid webhook declaration or predecessor')
        return WEBHOOK_RECORD
    if 'agent_automations' in capabilities:
        previous = dict(capabilities)
        declaration = previous.pop('agent_automations')
        ledger.require(ledger.canonical(declaration) == ledger.canonical(AUTOMATION_CAPABILITY) and
                       ledger.canonical(previous.get('agent_sessions')) == ledger.canonical(automation_session()) and
                       format_for(dict(previous, agent_sessions=MANAGED_TOOL_SESSION)) == TRANSLATOR_RECORD,
                       'invalid automation or session declaration or predecessor')
        return AUTOMATION_RECORD
    if 'translations' in capabilities.get('realtime', {}):
        transport = dict(capabilities['realtime'])
        declaration = transport.pop('translations')
        ledger.require(ledger.canonical(declaration) == ledger.canonical(TRANSLATOR_CAPABILITY)
                       and format_for(dict(capabilities, realtime=transport)) == CODE_RECORD,
                       'translation transports or predecessor differ')
        return TRANSLATOR_RECORD
    if 'hosted_python' in capabilities:
        previous = dict(capabilities)
        declaration = previous.pop('hosted_python')
        ledger.require(ledger.canonical(declaration) == ledger.canonical(CODE_CAPABILITY)
                       and format_for(previous) == SKILLS_RECORD,
                       'interpreter declaration or workspace predecessor differs')
        return CODE_RECORD
    if 'container_workspaces' in capabilities:
        previous = dict(capabilities)
        declaration = previous.pop('container_workspaces')
        ledger.require(ledger.canonical(declaration) == ledger.canonical(SKILLS_CAPABILITY)
                       and format_for(previous) == ASSISTANTS_RECORD,
                       'workspace declaration or Assistants predecessor differs')
        return SKILLS_RECORD
    if 'assistants' in capabilities:
        previous = dict(capabilities)
        declaration = previous.pop('assistants')
        ledger.require(ledger.canonical(declaration) == ledger.canonical(ASSISTANTS_CAPABILITY)
                       and format_for(previous) == TRANSLATION_RECORD,
                       'Assistants qualification requires native Runs and the released predecessor')
        return ASSISTANTS_RECORD
    if 'translations' in capabilities:
        previous = dict(capabilities)
        declaration = previous.pop('translations')
        ledger.require(ledger.canonical(declaration) == ledger.canonical(TRANSLATION_CAPABILITY)
                       and format_for(previous) == SUBAGENT_RECORD,
                       'translation qualification requires both native models and its predecessor')
        return TRANSLATION_RECORD
    if 'agent_session_subagents' in capabilities:
        previous = dict(capabilities)
        child = previous.pop('agent_session_subagents')
        ledger.require(ledger.canonical(child) == ledger.canonical(SUBAGENT_CAPABILITY)
                       and format_for(previous) == MANAGED_TOOL_RECORD,
                       'incomplete managed subagent or predecessor declaration')
        return SUBAGENT_RECORD
    sessions = capabilities.get('agent_sessions')
    if isinstance(sessions, dict) and 'time_awareness' in sessions:
        ledger.require(ledger.canonical(sessions) == ledger.canonical(MANAGED_TOOL_SESSION) and
                       format_for(dict(capabilities, agent_sessions=WORKSPACE_SESSION)) == ARTIFACT_RECORD,
                       'incomplete managed tool or predecessor declaration')
        return MANAGED_TOOL_RECORD
    if 'agent_session_artifacts' in capabilities:
        previous = dict(capabilities)
        artifacts = previous.pop('agent_session_artifacts')
        ledger.require(ledger.canonical(artifacts) == ledger.canonical(ARTIFACT_CAPABILITY) and
                       format_for(previous) == WORKSPACE_RECORD,
                       'artifact qualification requires immutable files and hosted workspaces')
        return ARTIFACT_RECORD
    if 'agent_environments' in capabilities:
        previous = dict(capabilities)
        workspace = previous.pop('agent_environments')
        ledger.require(ledger.canonical(workspace) == ledger.canonical(WORKSPACE_CAPABILITY) and
                       ledger.canonical(previous.get('agent_sessions')) == ledger.canonical(WORKSPACE_SESSION),
                       'invalid hosted workspace capabilities')
        previous['agent_sessions'] = OAUTH_SESSION
        ledger.require(format_for(previous) == ENVIRONMENT_RECORD,
                       'workspace requires published templates and traces')
        return WORKSPACE_RECORD
    if 'beta_query_selector' in capabilities.get('responses', {}):
        ledger.require(capabilities['responses']['beta_query_selector'] == 'beta=true',
                       'unknown qualified Responses Beta selector')
        if 'multi_agent' in capabilities['responses']:
            ledger.require(valid_multi_agent(capabilities['responses']['multi_agent']),
                'unknown qualified hosted Responses agent capabilities')
            if 'agent_registration' in capabilities:
                ledger.require(capabilities['agent_registration'] == REGISTRATION_CAPABILITY,
                               'unknown registered Agent configuration capability')
                if 'agent_sessions' in capabilities:
                    if 'agent_vaults' in capabilities:
                        if (ledger.canonical(capabilities['agent_vaults']) == ledger.canonical(VAULT_CAPABILITY)
                                and ledger.canonical(capabilities['agent_sessions']) == ledger.canonical(OAUTH_SESSION)):
                            if 'agent_environment_templates' in capabilities or 'agent_session_traces' in capabilities:
                                ledger.require(ledger.canonical(capabilities.get('agent_environment_templates')) ==
                                               ledger.canonical(TEMPLATE_CAPABILITY) and
                                               ledger.canonical(capabilities.get('agent_session_traces')) ==
                                               ledger.canonical(SESSION_TRACE_CAPABILITY),
                                               'incomplete environment or session trace qualification')
                                return ENVIRONMENT_RECORD
                            return OAUTH_RECORD
                        ledger.require(ledger.canonical(capabilities['agent_vaults']) ==
                                       ledger.canonical(VAULT_CAPABILITY) and
                                       ledger.canonical(capabilities['agent_sessions']) ==
                                       ledger.canonical(VAULT_SESSION),
                                       'unknown Agent Vault or MCP session capabilities')
                        return VAULT_RECORD
                    ledger.require(capabilities['agent_sessions'] == SESSION_CAPABILITY,
                                   'unknown qualified Agent session capabilities')
                    return SESSION_RECORD
                return REGISTRATION_RECORD
            return AGENT_RECORD_FORMAT
        return BETA_RECORD_FORMAT
    return RECORD_FORMAT


def attach(value, prior):
    """Store only the fields needed to recover the exact accepted old record."""
    prior_digest = record_hash(prior)
    envelope = _reuse_envelope(value, prior, prior_digest)
    if value['format'] == REGISTRATION_RECORD:
        from tools.serve_recovery import profile_duplex_reuse
        value['business']['realtime_duplex'] = profile_duplex_reuse.pack_text(
            value['business']['realtime_duplex'])
    value['reused_business'] = envelope
    ledger.require(record_hash(previous_record(value)) == prior_digest,
                   'Live qualification cannot reconstruct its accepted source')


def _reuse_envelope(value, prior, prior_digest):
    """Rebuild the reviewed migration from a predecessor hashed by the caller."""
    old = prior['identity']
    new = value['identity']
    previous = {k: prior[k] for k in METADATA}
    previous['engine'] = {k: old[k] for k in ('binary_sha256', 'protocol_sha256')}
    previous['ctimes'] = {n: row['ctime_ns'] for n, row in old['model_assets'].items()
                          if row['ctime_ns'] != new['model_assets'][n]['ctime_ns']}
    before, after = prior['capabilities'], value['capabilities']
    previous['capabilities'] = {k: v for k, v in before.items()
                                if k not in after or ledger.canonical(v) != ledger.canonical(after[k])}
    previous['added'] = sorted(after.keys() - before.keys())
    agent = value['format'] == AGENT_RECORD_FORMAT
    refresh = agent and prior['format'] == AGENT_RECORD_FORMAT
    registration = value['format'] == REGISTRATION_RECORD
    session = value['format'] == SESSION_RECORD
    vault = value['format'] == VAULT_RECORD
    oauth = value['format'] == OAUTH_RECORD
    templates = value['format'] == ENVIRONMENT_RECORD
    workspace = value['format'] == WORKSPACE_RECORD
    revision = value['format'] in REUSE_FORMAT and value['format'] != RECORD_FORMAT
    if value['format'] in (*SCOPED_BUSINESS_PREDECESSORS, EVAL_RUN_FROZEN_RANGE_RECORD, EVAL_RUN_ADMISSION_RECORD, EVAL_SCORE_RANGE_RECORD, CHAT_MEDIA_SOURCE_RECORD, MEDIAWIKI_LAG_RECORD, MEDIAWIKI_FULLTEXT_RECORD, CHATKIT_ATTACHMENT_PROJECTION_RECORD, CHATKIT_THREAD_METADATA_RECORD, CHAT_AUDIO_PARTS_RECORD, CACHED_BATCH_OUTPUT_RECORD, TEXT_PREFILL_HANDOFF_RECORD, SPEECH_REQUEST_SAMPLING_RECORD, LEGACY_TOOL_HISTORY_RECORD, CHAT_TOOL_HISTORY_ERRORS_RECORD, SPEECH_WEIGHT_UPLOAD_RECORD, FILE_EXPIRATION_RECORD, CHATKIT_COMMIT_RECORD, AMBIGUOUS_WRITE_RECORD, STORE_INITIALIZATION_RECORD, RESPONSES_BUDGET_RECORD, HOSTED_HISTORY_RECORD, CHATKIT_HISTORY_RECORD, FRAMING_RECORD, ASSET_MEMORY_RECORD, CHATKIT_LIMIT_RECORD, CHATKIT_DELEGATION_RECORD, ASYNC_POOL_RECORD, MEDIAWIKI_RECORD, CHATKIT_ADMISSION_RECORD, CHATKIT_QUOTE_RECORD, CHATKIT_SCHEMA_RECORD, WORKFLOW_PROGRAM_RECORD, WORKFLOW_MCP_RECORD, SPEECH_SELECTION_RECORD, PROMPT_VOICE_RECORD, WEB_PREVIEW_RECORD, MEDIA_DISCOVERY_RECORD, OUTBOUND_SIP_RECORD, TRANSCRIPTION_CREDENTIAL_RECORD, VECTOR_BATCH_RECORD, HOSTED_SKILL_RECORD, VECTOR_FILE_HANDOFF_RECORD, VAULT_NAME_RECORD, VAULT_METADATA_RECORD, METADATA_FILTER_RECORD, CHATKIT_TICKET_RECORD, GRAPHICS_RECORD, VECTOR_EXPIRATION_RECORD, ENVIRONMENT_FILE_PAGE_RECORD, VOICE_DELETION_RECORD, VECTOR_INGESTION_RECORD, STORE_VIEWS_RECORD, COMPLETION_LIMIT_RECORD, PROJECTION_RECORD, PRODUCER_RECORD, OVERLAP_DISCOVERY_RECORD, STREAM_TEXT_RECORD, WEB_PROVIDER_RECORD, BATCH_CANCEL_RECORD, DIAGNOSTIC_OUTPUT_RECORD, UPLOAD_COMPLETION_RECORD, PENDING_BROWSER_RECORD, ASSET_RETRIEVAL_RECORD, CURSOR_PAGE_RECORD, AGENT_TURN_CACHE_RECORD, RECORDING_DOWNLOAD_RECORD, NODE_SDK_RECORD, PROGRAM_SDK_RECORD, COMPACT_MEDIA_RECORD, COMPACT_WINDOW_RECORD, MCP_ERROR_RECORD, CACHE_RETENTION_RECORD, LAYER_RECORD, INTERRUPTED_RETRY_RECORD, GRID_RECORD, FORK_RECORD, CLIENT_SHELL_RECORD, PATCH_RECORD, LOCAL_SHELL_RECORD, APPROVAL_IDS_RECORD, COMPACT_RECORD, PARTS_RECORD, NULL_HISTORY_RECORD, TOOL_MAP_RECORD, REGION_RECORD, VIDEO_CLIP_RECORD, RESPONSE_FAILURE_RECORD, EVAL_CANCEL_RECORD, FRAME_RECORD, VISUAL_ANSWER_RECORD, MEDIA_HANDOFF_RECORD, SESSION_CONTROL_RECORD, CHATKIT_WIDGET_RECORD, CHATKIT_IMAGE_RECORD, CHATKIT_WORKFLOW_RECORD, CHATKIT_GENERATION_RECORD, CHATKIT_BROWSER_RECORD, CHATKIT_ACTIONS_RECORD, CHATKIT_RETRY_RECORD, STORED_REFUSAL_RECORD, TYPED_HISTORY_RECORD, TRACK_RECORD, CHARACTER_RECORD, COMPOSER_RECORD, PAGINATION_RECORD, UPLOAD_RECORD, FEEDBACK_RECORD, METEOR_RECORD, HISTORY_RECORD, SAFETY_RECORD, COSINE_RECORD, EVAL_RECORD, CHATKIT_RECORD, PREPARATION_RECORD, HOSTED_LIFECYCLE_RECORD, WEBHOOK_RECORD, AUTOMATION_RECORD):
        predecessors = {
            CHATKIT_IMAGE_DOMAINS_RETAINED_RECORD: (REALTIME_CREDENTIAL_RETAINED_RECORD, REALTIME_CREDENTIAL_RETAINED_REVIEWED, None, CHATKIT_IMAGE_DOMAINS_RETAINED_RECEIPT),
            REALTIME_CREDENTIAL_RETAINED_RECORD: (WORD_AUDIO_RETAINED_RECORD, WORD_AUDIO_RETAINED_REVIEWED, None, REALTIME_CREDENTIAL_RETAINED_RECEIPT),
            WORD_AUDIO_RETAINED_RECORD: (CHATKIT_SCOPE_RETAINED_RECORD, CHATKIT_SCOPE_RETAINED_REVIEWED, None, WORD_AUDIO_RETAINED_RECEIPT),
            CHATKIT_SCOPE_RETAINED_RECORD: (CHATKIT_STATUS_RETAINED_RECORD, CHATKIT_STATUS_RETAINED_REVIEWED, None, CHATKIT_SCOPE_RETAINED_RECEIPT),
            CHATKIT_STATUS_RETAINED_RECORD: (EVAL_LABEL_RETAINED_RECORD, EVAL_LABEL_RETAINED_REVIEWED, None, CHATKIT_STATUS_RETAINED_RECEIPT),
            EVAL_LABEL_RETAINED_RECORD: (EVAL_RUN_ADMISSION_RECORD, EVAL_RUN_ADMISSION_REVIEWED, None, EVAL_LABEL_RETAINED_RECEIPT),
            CHATKIT_IMAGE_DOMAINS_PRIMARY_RECORD: (REALTIME_CREDENTIAL_PRIMARY_RECORD, REALTIME_CREDENTIAL_PRIMARY_REVIEWED, None, CHATKIT_IMAGE_DOMAINS_PRIMARY_RECEIPT),
            REALTIME_CREDENTIAL_PRIMARY_RECORD: (WORD_AUDIO_PRIMARY_RECORD, WORD_AUDIO_PRIMARY_REVIEWED, None, REALTIME_CREDENTIAL_PRIMARY_RECEIPT),
            WORD_AUDIO_PRIMARY_RECORD: (CHATKIT_SCOPE_PRIMARY_RECORD, CHATKIT_SCOPE_PRIMARY_REVIEWED, None, WORD_AUDIO_PRIMARY_RECEIPT),
            CHATKIT_SCOPE_PRIMARY_RECORD: (CHATKIT_STATUS_PRIMARY_RECORD, CHATKIT_STATUS_PRIMARY_REVIEWED, None, CHATKIT_SCOPE_PRIMARY_RECEIPT),
            CHATKIT_STATUS_PRIMARY_RECORD: (EVAL_LABEL_PRIMARY_RECORD, EVAL_LABEL_PRIMARY_REVIEWED, None, CHATKIT_STATUS_PRIMARY_RECEIPT),
            EVAL_LABEL_PRIMARY_RECORD: (EVAL_RUN_FROZEN_RANGE_RECORD, EVAL_RUN_FROZEN_RANGE_REVIEWED, None, EVAL_LABEL_PRIMARY_RECEIPT),
            EVAL_RUN_FROZEN_RANGE_RECORD: (EVAL_RUN_ADMISSION_RECORD, EVAL_RUN_ADMISSION_REVIEWED, None, EVAL_RUN_FROZEN_RANGE_RECEIPT),
            EVAL_RUN_ADMISSION_RECORD: (EVAL_SCORE_RANGE_RECORD, EVAL_SCORE_RANGE_REVIEWED, None, EVAL_RUN_ADMISSION_RECEIPT),
            EVAL_SCORE_RANGE_RECORD: (CHAT_MEDIA_SOURCE_RECORD, CHAT_MEDIA_SOURCE_REVIEWED, None, EVAL_SCORE_RANGE_RECEIPT),
            CHAT_MEDIA_SOURCE_RECORD: (MEDIAWIKI_LAG_RECORD, MEDIAWIKI_LAG_REVIEWED, None, CHAT_MEDIA_SOURCE_RECEIPT),
            MEDIAWIKI_LAG_RECORD: (MEDIAWIKI_FULLTEXT_RECORD, MEDIAWIKI_FULLTEXT_REVIEWED, None, MEDIAWIKI_LAG_RECEIPT),
            MEDIAWIKI_FULLTEXT_RECORD: (CHATKIT_ATTACHMENT_PROJECTION_RECORD, CHATKIT_ATTACHMENT_PROJECTION_REVIEWED, None, MEDIAWIKI_FULLTEXT_RECEIPT),
            CHATKIT_ATTACHMENT_PROJECTION_RECORD: (CHATKIT_THREAD_METADATA_RECORD, CHATKIT_THREAD_METADATA_REVIEWED, None, CHATKIT_ATTACHMENT_PROJECTION_RECEIPT),
            CHATKIT_THREAD_METADATA_RECORD: (CHAT_AUDIO_PARTS_RECORD, CHAT_AUDIO_PARTS_REVIEWED, None, CHATKIT_THREAD_METADATA_RECEIPT),
            CHAT_AUDIO_PARTS_RECORD: (CACHED_BATCH_OUTPUT_RECORD, CACHED_BATCH_OUTPUT_REVIEWED, None, CHAT_AUDIO_PARTS_RECEIPT),
            CACHED_BATCH_OUTPUT_RECORD: (TEXT_PREFILL_HANDOFF_RECORD, TEXT_PREFILL_HANDOFF_REVIEWED, None, CACHED_BATCH_OUTPUT_RECEIPT),
            TEXT_PREFILL_HANDOFF_RECORD: (SPEECH_REQUEST_SAMPLING_RECORD, SPEECH_REQUEST_SAMPLING_REVIEWED, None, TEXT_PREFILL_HANDOFF_RECEIPT),
            SPEECH_REQUEST_SAMPLING_RECORD: (LEGACY_TOOL_HISTORY_RECORD, LEGACY_TOOL_HISTORY_REVIEWED, None, SPEECH_REQUEST_SAMPLING_RECEIPT),
            LEGACY_TOOL_HISTORY_RECORD: (CHAT_TOOL_HISTORY_ERRORS_RECORD, CHAT_TOOL_HISTORY_ERRORS_REVIEWED, None, LEGACY_TOOL_HISTORY_RECEIPT),
            CHAT_TOOL_HISTORY_ERRORS_RECORD: (SPEECH_WEIGHT_UPLOAD_RECORD, SPEECH_WEIGHT_UPLOAD_REVIEWED, None, CHAT_TOOL_HISTORY_ERRORS_RECEIPT),
            SPEECH_WEIGHT_UPLOAD_RECORD: (FILE_EXPIRATION_RECORD, FILE_EXPIRATION_REVIEWED, None, SPEECH_WEIGHT_UPLOAD_RECEIPT),
            FILE_EXPIRATION_RECORD: (CHATKIT_COMMIT_RECORD, CHATKIT_COMMIT_REVIEWED, None, FILE_EXPIRATION_RECEIPT),
            CHATKIT_COMMIT_RECORD: (AMBIGUOUS_WRITE_RECORD, AMBIGUOUS_WRITE_REVIEWED, None, CHATKIT_COMMIT_RECEIPT),
            AMBIGUOUS_WRITE_RECORD: (STORE_INITIALIZATION_RECORD, STORE_INITIALIZATION_REVIEWED, None, AMBIGUOUS_WRITE_RECEIPT),
            STORE_INITIALIZATION_RECORD: (RESPONSES_BUDGET_RECORD, RESPONSES_BUDGET_REVIEWED, None, STORE_INITIALIZATION_RECEIPT),
            RESPONSES_BUDGET_RECORD: (HOSTED_HISTORY_RECORD, HOSTED_HISTORY_REVIEWED, None, RESPONSES_BUDGET_RECEIPT),
            HOSTED_HISTORY_RECORD: (CHATKIT_HISTORY_RECORD, CHATKIT_HISTORY_REVIEWED, None, HOSTED_HISTORY_RECEIPT),
            CHATKIT_HISTORY_RECORD: (FRAMING_RECORD, FRAMING_REVIEWED, None, CHATKIT_HISTORY_RECEIPT),
            FRAMING_RECORD: (ASSET_MEMORY_RECORD, ASSET_MEMORY_REVIEWED, None, FRAMING_RECEIPT),
            ASSET_MEMORY_RECORD: (CHATKIT_LIMIT_RECORD, CHATKIT_LIMIT_REVIEWED, None, ASSET_MEMORY_RECEIPT),
            CHATKIT_LIMIT_RECORD: (CHATKIT_DELEGATION_RECORD, CHATKIT_DELEGATION_REVIEWED, None, CHATKIT_LIMIT_RECEIPT),
            CHATKIT_DELEGATION_RECORD: (ASYNC_POOL_RECORD, ASYNC_POOL_REVIEWED, None, CHATKIT_DELEGATION_RECEIPT),
            ASYNC_POOL_RECORD: (MEDIAWIKI_RECORD, MEDIAWIKI_REVIEWED, 'cuda_async_pool', ASYNC_POOL_RECEIPT),
            MEDIAWIKI_RECORD: (CHATKIT_ADMISSION_RECORD, CHATKIT_ADMISSION_REVIEWED, None, MEDIAWIKI_RECEIPT),
            CHATKIT_ADMISSION_RECORD: (CHATKIT_QUOTE_RECORD, CHATKIT_QUOTE_REVIEWED, None, CHATKIT_ADMISSION_RECEIPT),
            CHATKIT_QUOTE_RECORD: (CHATKIT_SCHEMA_RECORD, CHATKIT_SCHEMA_REVIEWED, None, CHATKIT_QUOTE_RECEIPT),
            CHATKIT_SCHEMA_RECORD: (WORKFLOW_PROGRAM_RECORD, WORKFLOW_PROGRAM_REVIEWED, None, CHATKIT_SCHEMA_RECEIPT),
            WORKFLOW_PROGRAM_RECORD: (WORKFLOW_MCP_RECORD, WORKFLOW_MCP_REVIEWED, None, WORKFLOW_PROGRAM_RECEIPT),
            WORKFLOW_MCP_RECORD: (SPEECH_SELECTION_RECORD, SPEECH_SELECTION_REVIEWED, None, WORKFLOW_MCP_RECEIPT),
            SPEECH_SELECTION_RECORD: (PROMPT_VOICE_RECORD, PROMPT_VOICE_REVIEWED, None, SPEECH_SELECTION_RECEIPT),
            PROMPT_VOICE_RECORD: (WEB_PREVIEW_RECORD, WEB_PREVIEW_REVIEWED, None, PROMPT_VOICE_RECEIPT),
            WEB_PREVIEW_RECORD: (MEDIA_DISCOVERY_RECORD, MEDIA_DISCOVERY_REVIEWED,
                                 None, WEB_PREVIEW_RECEIPT),
            MEDIA_DISCOVERY_RECORD: (OUTBOUND_SIP_RECORD, OUTBOUND_SIP_REVIEWED,
                                    None, MEDIA_DISCOVERY_RECEIPT),
            OUTBOUND_SIP_RECORD: (TRANSCRIPTION_CREDENTIAL_RECORD, TRANSCRIPTION_CREDENTIAL_REVIEWED, None, OUTBOUND_SIP_RECEIPT),
            TRANSCRIPTION_CREDENTIAL_RECORD: (VECTOR_BATCH_RECORD, VECTOR_BATCH_REVIEWED, None, TRANSCRIPTION_CREDENTIAL_RECEIPT),
            VECTOR_BATCH_RECORD: (HOSTED_SKILL_RECORD, HOSTED_SKILL_REVIEWED, None, VECTOR_BATCH_RECEIPT),
            HOSTED_SKILL_RECORD: (VECTOR_FILE_HANDOFF_RECORD, VECTOR_FILE_HANDOFF_REVIEWED, None, HOSTED_SKILL_RECEIPT),
            VECTOR_FILE_HANDOFF_RECORD: (VAULT_NAME_RECORD, VAULT_NAME_REVIEWED, None, VECTOR_FILE_HANDOFF_RECEIPT),
            VAULT_NAME_RECORD: (VAULT_METADATA_RECORD, VAULT_METADATA_REVIEWED, None, VAULT_NAME_RECEIPT),
            VAULT_METADATA_RECORD: (METADATA_FILTER_RECORD, METADATA_FILTER_REVIEWED, None, VAULT_METADATA_RECEIPT),
            METADATA_FILTER_RECORD: (CHATKIT_TICKET_RECORD, CHATKIT_TICKET_REVIEWED, None, METADATA_FILTER_RECEIPT),
            CHATKIT_TICKET_RECORD: (GRAPHICS_RECORD, GRAPHICS_REVIEWED, None, CHATKIT_TICKET_RECEIPT),
            GRAPHICS_RECORD: (VECTOR_EXPIRATION_RECORD, VECTOR_EXPIRATION_REVIEWED, None, GRAPHICS_RECEIPT),
            VECTOR_EXPIRATION_RECORD: (ENVIRONMENT_FILE_PAGE_RECORD, ENVIRONMENT_FILE_PAGE_REVIEWED, None, VECTOR_EXPIRATION_RECEIPT),
            ENVIRONMENT_FILE_PAGE_RECORD: (VOICE_DELETION_RECORD, VOICE_DELETION_REVIEWED, None, ENVIRONMENT_FILE_PAGE_RECEIPT),
            VOICE_DELETION_RECORD: (VECTOR_INGESTION_RECORD, VECTOR_INGESTION_REVIEWED, None, VOICE_DELETION_RECEIPT),
            VECTOR_INGESTION_RECORD: (STORE_VIEWS_RECORD, STORE_VIEWS_REVIEWED, None, VECTOR_INGESTION_RECEIPT),
            STORE_VIEWS_RECORD: (COMPLETION_LIMIT_RECORD, COMPLETION_LIMIT_REVIEWED, None, STORE_VIEWS_RECEIPT),
            COMPLETION_LIMIT_RECORD: (PROJECTION_RECORD, PROJECTION_REVIEWED, None, COMPLETION_LIMIT_RECEIPT),
            PROJECTION_RECORD: (PRODUCER_RECORD, PRODUCER_REVIEWED, None, PROJECTION_RECEIPT),
            PRODUCER_RECORD: (OVERLAP_DISCOVERY_RECORD, OVERLAP_DISCOVERY_REVIEWED,
                              None, PRODUCER_RECEIPT),
            OVERLAP_DISCOVERY_RECORD: (STREAM_TEXT_RECORD, STREAM_TEXT_REVIEWED,
                                       None, OVERLAP_DISCOVERY_RECEIPT),
            STREAM_TEXT_RECORD: (WEB_PROVIDER_RECORD, WEB_PROVIDER_REVIEWED,
                                 None, STREAM_TEXT_RECEIPT),
            WEB_PROVIDER_RECORD: (BATCH_CANCEL_RECORD, BATCH_CANCEL_REVIEWED,
                                      None, WEB_PROVIDER_RECEIPT),
            BATCH_CANCEL_RECORD: (DIAGNOSTIC_OUTPUT_RECORD, DIAGNOSTIC_OUTPUT_REVIEWED,
                                      None, BATCH_CANCEL_RECEIPT),
            DIAGNOSTIC_OUTPUT_RECORD: (UPLOAD_COMPLETION_RECORD, UPLOAD_COMPLETION_REVIEWED,
                                      None, DIAGNOSTIC_OUTPUT_RECEIPT),
            UPLOAD_COMPLETION_RECORD: (PENDING_BROWSER_RECORD, PENDING_BROWSER_REVIEWED,
                                      None, UPLOAD_COMPLETION_RECEIPT),
            PENDING_BROWSER_RECORD: (ASSET_RETRIEVAL_RECORD, ASSET_RETRIEVAL_REVIEWED,
                                      None, PENDING_BROWSER_RECEIPT),
            ASSET_RETRIEVAL_RECORD: (CURSOR_PAGE_RECORD, CURSOR_PAGE_REVIEWED,
                                      None, ASSET_RETRIEVAL_RECEIPT),
            CURSOR_PAGE_RECORD: (AGENT_TURN_CACHE_RECORD, AGENT_TURN_CACHE_REVIEWED,
                                      None, CURSOR_PAGE_RECEIPT),
            AGENT_TURN_CACHE_RECORD: (RECORDING_DOWNLOAD_RECORD, RECORDING_DOWNLOAD_REVIEWED,
                                      None, AGENT_TURN_CACHE_RECEIPT),
            RECORDING_DOWNLOAD_RECORD: (NODE_SDK_RECORD, NODE_SDK_REVIEWED,
                                       None, RECORDING_DOWNLOAD_RECEIPT),
            NODE_SDK_RECORD: (PROGRAM_SDK_RECORD, PROGRAM_SDK_REVIEWED, None, NODE_SDK_RECEIPT),
            PROGRAM_SDK_RECORD: (COMPACT_MEDIA_RECORD, COMPACT_MEDIA_REVIEWED, None, PROGRAM_SDK_RECEIPT),
            COMPACT_MEDIA_RECORD: (MCP_ERROR_RECORD, MCP_ERROR_REVIEWED, None, COMPACT_MEDIA_RECEIPT),
            COMPACT_WINDOW_RECORD: (MCP_ERROR_RECORD, MCP_ERROR_REVIEWED, None, COMPACT_WINDOW_RECEIPT),
            MCP_ERROR_RECORD: (CACHE_RETENTION_RECORD, CACHE_RETENTION_REVIEWED, None, MCP_ERROR_RECEIPT),
            CACHE_RETENTION_RECORD: (LAYER_RECORD, LAYER_REVIEWED, None, CACHE_RETENTION_RECEIPT),
            LAYER_RECORD: (INTERRUPTED_RETRY_RECORD, INTERRUPTED_RETRY_REVIEWED, None, LAYER_RECEIPT),
            INTERRUPTED_RETRY_RECORD: (GRID_RECORD, GRID_REVIEWED, None, INTERRUPTED_RETRY_RECEIPT),
            GRID_RECORD: (FORK_RECORD, FORK_REVIEWED, None, GRID_RECEIPT),
            FORK_RECORD: (CLIENT_SHELL_RECORD, CLIENT_SHELL_REVIEWED, None, FORK_RECEIPT),
            CLIENT_SHELL_RECORD: (PATCH_RECORD, PATCH_REVIEWED, None, CLIENT_SHELL_RECEIPT),
            PATCH_RECORD: (LOCAL_SHELL_RECORD, LOCAL_SHELL_REVIEWED, None, PATCH_RECEIPT),
            LOCAL_SHELL_RECORD: (APPROVAL_IDS_RECORD, APPROVAL_IDS_REVIEWED, None, LOCAL_SHELL_RECEIPT),
            APPROVAL_IDS_RECORD: (COMPACT_RECORD, COMPACT_REVIEWED, None, APPROVAL_IDS_RECEIPT),
            COMPACT_RECORD: (PARTS_RECORD, PARTS_REVIEWED, None, COMPACT_RECEIPT),
            PARTS_RECORD: (NULL_HISTORY_RECORD, NULL_HISTORY_REVIEWED, None, PARTS_RECEIPT),
            NULL_HISTORY_RECORD: (TOOL_MAP_RECORD, TOOL_MAP_REVIEWED, None, NULL_HISTORY_RECEIPT),
            TOOL_MAP_RECORD: (REGION_RECORD, REGION_REVIEWED, None, TOOL_MAP_RECEIPT),
            REGION_RECORD: (VIDEO_CLIP_RECORD, VIDEO_CLIP_REVIEWED, None, REGION_RECEIPT),
            VIDEO_CLIP_RECORD: (RESPONSE_FAILURE_RECORD, RESPONSE_FAILURE_REVIEWED, None, VIDEO_CLIP_RECEIPT),
            RESPONSE_FAILURE_RECORD: (EVAL_CANCEL_RECORD, EVAL_CANCEL_REVIEWED, None, RESPONSE_FAILURE_RECEIPT),
            EVAL_CANCEL_RECORD: (FRAME_RECORD, FRAME_REVIEWED, None, EVAL_CANCEL_RECEIPT),
            FRAME_RECORD: (VISUAL_ANSWER_RECORD, VISUAL_ANSWER_REVIEWED, None, FRAME_RECEIPT),
            VISUAL_ANSWER_RECORD: (MEDIA_HANDOFF_RECORD, MEDIA_HANDOFF_REVIEWED, None, VISUAL_ANSWER_RECEIPT),
            MEDIA_HANDOFF_RECORD: (SESSION_CONTROL_RECORD, SESSION_CONTROL_REVIEWED, None, MEDIA_HANDOFF_RECEIPT),
            SESSION_CONTROL_RECORD: (CHATKIT_WIDGET_RECORD, CHATKIT_WIDGET_REVIEWED, None, SESSION_CONTROL_RECEIPT),
            CHATKIT_WIDGET_RECORD: (CHATKIT_IMAGE_RECORD, CHATKIT_IMAGE_REVIEWED, None, CHATKIT_WIDGET_RECEIPT),
            CHATKIT_IMAGE_RECORD: (CHATKIT_WORKFLOW_RECORD, CHATKIT_WORKFLOW_REVIEWED, None, CHATKIT_IMAGE_RECEIPT),
            CHATKIT_WORKFLOW_RECORD: (CHATKIT_GENERATION_RECORD, CHATKIT_GENERATION_REVIEWED, None, CHATKIT_WORKFLOW_RECEIPT),
            CHATKIT_GENERATION_RECORD: (CHATKIT_BROWSER_RECORD, CHATKIT_BROWSER_REVIEWED, None, CHATKIT_GENERATION_RECEIPT),
            CHATKIT_BROWSER_RECORD: (CHATKIT_ACTIONS_RECORD, CHATKIT_ACTIONS_REVIEWED, None, CHATKIT_BROWSER_RECEIPT),
            CHATKIT_ACTIONS_RECORD: (CHATKIT_RETRY_RECORD, CHATKIT_RETRY_REVIEWED, None, CHATKIT_ACTIONS_RECEIPT),
            CHATKIT_RETRY_RECORD: (STORED_REFUSAL_RECORD, STORED_REFUSAL_REVIEWED, None, CHATKIT_RETRY_RECEIPT),
            STORED_REFUSAL_RECORD: (TYPED_HISTORY_RECORD, TYPED_HISTORY_REVIEWED, None, STORED_REFUSAL_RECEIPT),
            TYPED_HISTORY_RECORD: (TRACK_RECORD, TRACK_REVIEWED, None, TYPED_HISTORY_RECEIPT),
            TRACK_RECORD: (CHARACTER_RECORD, CHARACTER_REVIEWED, None, TRACK_RECEIPT),
            CHARACTER_RECORD: (COMPOSER_RECORD, COMPOSER_REVIEWED, 'video_characters', CHARACTER_RECEIPT),
            COMPOSER_RECORD: (PAGINATION_RECORD, PAGINATION_REVIEWED, None, COMPOSER_RECEIPT),
            PAGINATION_RECORD: (UPLOAD_RECORD, UPLOAD_REVIEWED, None, PAGINATION_RECEIPT),
            UPLOAD_RECORD: (FEEDBACK_RECORD, FEEDBACK_REVIEWED, None, 'chatkit-upload-handoff.json'),
            FEEDBACK_RECORD: (METEOR_RECORD, METEOR_REVIEWED, None, 'chatkit-feedback-handoff.json'),
            METEOR_RECORD: (HISTORY_RECORD, HISTORY_REVIEWED, None, 'eval-meteor-handoff.json'),
            HISTORY_RECORD: (SAFETY_RECORD, SAFETY_REVIEWED, None, 'history-arguments-handoff.json'),
            SAFETY_RECORD: (COSINE_RECORD, COSINE_REVIEWED, 'project_safety', 'project-safety-handoff.json'),
            COSINE_RECORD: (EVAL_RECORD, EVAL_REVIEWED, 'eval_embedding_grader', 'eval-cosine-handoff.json'),
            EVAL_RECORD: (CHATKIT_RECORD, CHATKIT_REVIEWED, 'evals', 'eval-handoff.json'),
            CHATKIT_RECORD: (PREPARATION_RECORD, PREPARATION_REVIEWED, 'chatkit', 'chatkit-handoff.json'),
            PREPARATION_RECORD: (HOSTED_LIFECYCLE_RECORD, HOSTED_LIFECYCLE_REVIEWED,
                                 'hosted_environment_preparation', 'preparation-handoff.json'),
            HOSTED_LIFECYCLE_RECORD: (WEBHOOK_RECORD, WEBHOOK_REVIEWED, 'hosted_environment_lifecycle',
                                      'environment-handoff.json'),
            WEBHOOK_RECORD: (AUTOMATION_RECORD, AUTOMATION_REVIEWED, 'webhooks', 'webhook-handoff.json'),
            AUTOMATION_RECORD: (TRANSLATOR_RECORD, TRANSLATOR_REVIEWED, 'agent_automations', 'automation-handoff.json'),
        }
        previous_format, reviewed, added, receipt = predecessors[value['format']]
        changed = {'protocol_source_sha256'}
        if value['format'] in SCOPED_BUSINESS_PREDECESSORS:
            receipt, witnesses, accepted, *_ = SCOPED_BUSINESS_PREDECESSORS[value['format']]
            scoped_live_witness(value, witnesses, receipt, accepted, 'Scoped business operation')
            ledger.require(prior['identity']['binary_sha256'] != value['identity']['binary_sha256'] and
                           before['protocol_source_sha256'] == prior['identity']['protocol_sha256'] and
                           after['protocol_source_sha256'] == value['identity']['protocol_sha256'] and
                           before['protocol_source_sha256'] != after['protocol_source_sha256'],
                           'business updates require distinct measured executable and protocol identities')
        if value['format'] == EVAL_RUN_FROZEN_RANGE_RECORD:
            eval_run_frozen_range_witness(value)
            ledger.require(prior['identity']['binary_sha256'] != value['identity']['binary_sha256'] and
                           before['protocol_source_sha256'] == prior['identity']['protocol_sha256'] and
                           after['protocol_source_sha256'] == value['identity']['protocol_sha256'] and
                           before['protocol_source_sha256'] != after['protocol_source_sha256'],
                           'Durable Evals defaults and bidirectional run recovery requires measured executable and protocol identities')
        if value['format'] == EVAL_RUN_ADMISSION_RECORD:
            eval_run_admission_witness(value)
            ledger.require(prior['identity']['binary_sha256'] != value['identity']['binary_sha256'] and
                           before['protocol_source_sha256'] == prior['identity']['protocol_sha256'] and
                           after['protocol_source_sha256'] == value['identity']['protocol_sha256'] and
                           before['protocol_source_sha256'] != after['protocol_source_sha256'],
                           'Legacy Evals admission and resumed signed scores requires measured executable and protocol identities')
        if value['format'] == EVAL_SCORE_RANGE_RECORD:
            eval_score_range_witness(value)
            ledger.require(prior['identity']['binary_sha256'] != value['identity']['binary_sha256'] and
                           before['protocol_source_sha256'] == prior['identity']['protocol_sha256'] and
                           after['protocol_source_sha256'] == value['identity']['protocol_sha256'] and
                           before['protocol_source_sha256'] != after['protocol_source_sha256'],
                           'Evals grading requires measured executable and protocol identities')
        if value['format'] == CHAT_MEDIA_SOURCE_RECORD:
            chat_media_source_witness(value)
            ledger.require(prior['identity']['binary_sha256'] != value['identity']['binary_sha256'] and
                           before['protocol_source_sha256'] == prior['identity']['protocol_sha256'] and
                           after['protocol_source_sha256'] == value['identity']['protocol_sha256'] and
                           before['protocol_source_sha256'] != after['protocol_source_sha256'],
                           'Chat input errors require measured executable and protocol identities')
        if value['format'] == MEDIAWIKI_LAG_RECORD:
            mediawiki_lag_witness(value)
            ledger.require(prior['identity']['binary_sha256'] != value['identity']['binary_sha256'] and
                           before['protocol_source_sha256'] == prior['identity']['protocol_sha256'] and
                           after['protocol_source_sha256'] == value['identity']['protocol_sha256'] and
                           before['protocol_source_sha256'] != after['protocol_source_sha256'],
                           'Replica lag isolation requires measured executable and protocol identities')
        if value['format'] == MEDIAWIKI_FULLTEXT_RECORD:
            mediawiki_fulltext_witness(value)
            changed.update(('web_search', 'responses'))
            earlier = mediawiki_prior_capabilities(after, full_text=True)
            ledger.require(all(ledger.canonical(earlier[key]) == ledger.canonical(before[key])
                               for key in ('web_search', 'responses')) and
                           before['protocol_source_sha256'] == prior['identity']['protocol_sha256'] and
                           after['protocol_source_sha256'] == value['identity']['protocol_sha256'] and
                           before['protocol_source_sha256'] != after['protocol_source_sha256'] and
                           prior['identity']['binary_sha256'] != value['identity']['binary_sha256'],
                           'unreviewed full-text search capability or executable transition')
        if value['format'] == CHATKIT_ATTACHMENT_PROJECTION_RECORD:
            chatkit_attachment_projection_witness(value)
            ledger.require(prior['identity']['binary_sha256'] != value['identity']['binary_sha256'] and
                           before['protocol_source_sha256'] == prior['identity']['protocol_sha256'] and
                           after['protocol_source_sha256'] == value['identity']['protocol_sha256'] and
                           before['protocol_source_sha256'] != after['protocol_source_sha256'],
                           'ChatKit attachment responses require measured executable and protocol identities')
        if value['format'] == CHATKIT_THREAD_METADATA_RECORD:
            chatkit_thread_metadata_witness(value)
            ledger.require(prior['identity']['binary_sha256'] != value['identity']['binary_sha256'] and
                           before['protocol_source_sha256'] == prior['identity']['protocol_sha256'] and
                           after['protocol_source_sha256'] == value['identity']['protocol_sha256'] and
                           before['protocol_source_sha256'] != after['protocol_source_sha256'],
                           'ChatKit thread responses require measured executable and protocol identities')
        if value['format'] == CHAT_AUDIO_PARTS_RECORD:
            chat_audio_parts_witness(value)
            ledger.require(prior['identity']['binary_sha256'] != value['identity']['binary_sha256'] and
                           before['protocol_source_sha256'] == prior['identity']['protocol_sha256'] and
                           after['protocol_source_sha256'] == value['identity']['protocol_sha256'] and
                           before['protocol_source_sha256'] != after['protocol_source_sha256'],
                           'Chat audio history requires measured executable and protocol identities')
        if value['format'] == CACHED_BATCH_OUTPUT_RECORD:
            cached_batch_output_witness(value)
            ledger.require(prior['identity']['binary_sha256'] != value['identity']['binary_sha256'] and
                           before['protocol_source_sha256'] == prior['identity']['protocol_sha256'] and
                           after['protocol_source_sha256'] == value['identity']['protocol_sha256'] and
                           before['protocol_source_sha256'] != after['protocol_source_sha256'],
                           'cached Chat Batch needs both measured executable and protocol identities')
        if value['format'] == TEXT_PREFILL_HANDOFF_RECORD:
            text_prefill_handoff_witness(value)
            ledger.require(prior['identity']['binary_sha256'] != value['identity']['binary_sha256'] and
                           before['protocol_source_sha256'] == prior['identity']['protocol_sha256'] and
                           after['protocol_source_sha256'] == value['identity']['protocol_sha256'] and
                           before['protocol_source_sha256'] != after['protocol_source_sha256'],
                           'text prefill needs the measured binary and both compiled protocol identities')
        if value['format'] == SPEECH_REQUEST_SAMPLING_RECORD:
            speech_request_sampling_witness(value)
            ledger.require(prior['identity']['binary_sha256'] != value['identity']['binary_sha256'] and
                           prior['identity']['protocol_sha256'] == value['identity']['protocol_sha256'],
                           'speech sampler must change the binary while retaining the Chat protocol')
            changed.clear()
        if value['format'] == LEGACY_TOOL_HISTORY_RECORD:
            legacy_tool_history_witness(value)
        if value['format'] == CHAT_TOOL_HISTORY_ERRORS_RECORD:
            chat_tool_history_errors_witness(value)
        if value['format'] == SPEECH_WEIGHT_UPLOAD_RECORD:
            speech_weight_upload_witness(value)
        if value['format'] == FILE_EXPIRATION_RECORD:
            file_expiration_witness(value)
        if value['format'] == CHATKIT_COMMIT_RECORD:
            chatkit_commit_witness(value)
        if value['format'] == AMBIGUOUS_WRITE_RECORD:
            ambiguous_write_witness(value)
        if value['format'] == STORE_INITIALIZATION_RECORD:
            store_initialization_witness(value)
        if value['format'] == RESPONSES_BUDGET_RECORD:
            observed = responses_budget_witness(value)
            ledger.require(before['template']['renderer_source_sha256'] == observed['renderer_predecessor']
                           and after['template']['renderer_source_sha256'] == observed['renderer'],
                           'template renderer must match the two observed executables')
        if value['format'] == HOSTED_HISTORY_RECORD:
            hosted_history_witness(value)
        if value['format'] == CHATKIT_HISTORY_RECORD:
            chatkit_history_witness(value)
        if value['format'] == FRAMING_RECORD:
            framing_witness(value)
        if value['format'] == ASSET_MEMORY_RECORD:
            asset_memory_witness(value)
        if value['format'] == CHATKIT_LIMIT_RECORD:
            chatkit_limit_witness(value)
        if value['format'] == CHATKIT_DELEGATION_RECORD:
            chatkit_delegation_witness(value)
        if value['format'] == ASYNC_POOL_RECORD:
            async_pool_witness(value)
            async_pool_prior_capabilities(after)
        if value['format'] == MEDIAWIKI_RECORD:
            changed.update(('web_search', 'responses'))
            mediawiki_witness(value)
            earlier = mediawiki_prior_capabilities(after)
            ledger.require(all(ledger.canonical(earlier[key]) == ledger.canonical(before[key])
                               for key in ('web_search', 'responses')),
                           'web search qualification changed unreviewed capabilities')
        if value['format'] == CHATKIT_ADMISSION_RECORD:
            chatkit_admission_witness(value)
        if value['format'] == CHATKIT_QUOTE_RECORD:
            chatkit_quote_witness(value)
        if value['format'] == CHATKIT_SCHEMA_RECORD:
            chatkit_schema_witness(value)
        if value['format'] == WORKFLOW_PROGRAM_RECORD:
            changed.update(('chatkit', 'agent_sessions'))
            workflow_program_witness(value)
            earlier = prior_workflow_program_tools(after)
            ledger.require(earlier is not None and all(
                ledger.canonical(earlier[key]) == ledger.canonical(before[key])
                for key in ('chatkit', 'agent_sessions')),
                'unreviewed registered application tool capability change')
        if value['format'] == WORKFLOW_MCP_RECORD:
            changed.add('chatkit')
            workflow_mcp_witness(value)
            ledger.require('workflow_mcp' not in before['chatkit'] and
                           ledger.canonical(after['chatkit']) == ledger.canonical(
                               dict(before['chatkit'], workflow_mcp=WORKFLOW_MCP)),
                           'unreviewed ChatKit workflow capability change')
        if value['format'] == SPEECH_SELECTION_RECORD:
            speech_selection_witness(value)
        if value['format'] == PROMPT_VOICE_RECORD:
            changed.add('voice_registration')
            source = prompt_voice_witness(value['business'], value['profile'])
            ledger.require('native_tts_design' not in prior['identity'] and
                           'native_tts_design' in new and 'prompt_voice' not in prior['business'] and
                           prior_voice_registration(after['voice_registration']) == before['voice_registration'] and
                           source['lease_sha256'] == value['environment']['lease_result_sha256'],
                           'prompt voice lacks the role-specific issued audio and lease')
        if value['format'] == OUTBOUND_SIP_RECORD:
            changed.add('live')
            expected = dict(before['live'], sip_outbound=OUTBOUND_SIP_CAPABILITY,
                            sip_inbound_trunks='configured_file')
            ledger.require(ledger.canonical(expected) == ledger.canonical(after['live']),
                           'only the reviewed outgoing SIP discovery can change')
        if value['format'] == PRODUCER_RECORD:
            changed.add('responses')
            old_responses = before['responses']
            items = list(old_responses['output_items'])
            previous_agent = old_responses['multi_agent']
            ledger.require('code_interpreter_call' not in items and 'output_items' not in previous_agent
                           and 'web_search_call' in items and valid_multi_agent(previous_agent),
                           'unrecognized preceding Responses declaration')
            items.insert(items.index('web_search_call') + 1, 'code_interpreter_call')
            expected = dict(old_responses, output_items=items,
                            multi_agent=dict(previous_agent, output_items=list(MULTI_AGENT_OUTPUT_TYPES)))
            ledger.require(ledger.canonical(after['responses']) == ledger.canonical(expected),
                           'only the qualified producer declarations may change')
        if value['format'] == OVERLAP_DISCOVERY_RECORD:
            changed.add('transcriptions')
            old_asr = before['transcriptions']
            ledger.require(old_asr.get('remaining_native_work') == ['overlap_diarization']
                           and old_asr.get('separator', {}).get('configured') is True
                           and ledger.canonical(after['transcriptions']) ==
                               ledger.canonical(dict(old_asr, remaining_native_work=[])),
                           'only the qualified two-speaker completion declaration may change')
        if value['format'] == WEB_PROVIDER_RECORD:
            changed.update(('web_search', 'responses'))
            web = dict(before['web_search'], optional_providers={'mwmbl_v2': True})
            responses = dict(before['responses'], web_search=dict(
                before['responses']['web_search'], optional_providers={'mwmbl_v2': True}))
            ledger.require(ledger.canonical(after['web_search']) == ledger.canonical(web) and
                           ledger.canonical(after['responses']) == ledger.canonical(responses),
                           'only the declared optional web provider can change')
        if value['format'] == CLIENT_SHELL_RECORD:
            changed.add('responses')
            ledger.require(ledger.canonical(after['responses']) ==
                           ledger.canonical(client_shell_capability(before['responses'])),
                           'only the qualified client shell contract may change')
        if value['format'] == PATCH_RECORD:
            changed.add('responses')
            ledger.require(ledger.canonical(after['responses']) ==
                           ledger.canonical(client_patch_capability(before['responses'])),
                           'only the qualified patch contract may change')
        if value['format'] == LOCAL_SHELL_RECORD:
            changed.add('responses')
            ledger.require(ledger.canonical(after['responses']) ==
                           ledger.canonical(local_shell_capability(before['responses'])),
                           'only the qualified client shell contract may change')
        if value['format'] in (VIDEO_CLIP_RECORD, REGION_RECORD, GRID_RECORD, LAYER_RECORD, GRAPHICS_RECORD):
            upgrade = {VIDEO_CLIP_RECORD: clipped_file_inputs, REGION_RECORD: region_file_inputs,
                       GRID_RECORD: track_grid_file_inputs, LAYER_RECORD: layer_file_inputs,
                       GRAPHICS_RECORD: graphics_file_inputs}[value['format']]
            changed.add('file_inputs')
            ledger.require(ledger.canonical(after['file_inputs']) ==
                           ledger.canonical(upgrade(before['file_inputs'])),
                           'only the qualified video input declaration may change')
        if value['format'] == CHAT_TOOL_HISTORY_ERRORS_RECORD:
            changed.add('template')
            updated = dict(before['template'], **{'renderer_source_sha256': 'fc8eddbd0d150839ba8a96ae7c66328d96aec0db9030b04d7a94c3956d3afb90', 'tool_history_source_sha256': '0cdad43c59a930bcde34f68ffb5041df350401dc08ac9bba4cce77e819a0c166'})
            ledger.require(ledger.canonical(after['template']) == ledger.canonical(updated),
                           'unexpected Chat tool-history template declaration')
        if value['format'] in (RESPONSES_BUDGET_RECORD, TYPED_HISTORY_RECORD, VISUAL_ANSWER_RECORD, FRAME_RECORD, TOOL_MAP_RECORD, NULL_HISTORY_RECORD):
            changed.add('template')
            renderer = after['template'].get('renderer_source_sha256')
            ledger.require(isinstance(renderer, str) and ledger.HASH.fullmatch(renderer)
                           and renderer != before['template']['renderer_source_sha256']
                           and ledger.canonical(dict(before['template'], renderer_source_sha256=renderer))
                           == ledger.canonical(after['template']),
                           'only the qualified template renderer can change')
        if value['format'] == HISTORY_RECORD:
            changed.update(('template', 'tools'))
            template = dict(before['template'])
            for field in ('renderer_source_sha256', 'tool_history_source_sha256'):
                fingerprint = after['template'].get(field)
                ledger.require(type(fingerprint) is str and ledger.HASH.fullmatch(fingerprint),
                               'missing qualified tool history implementation')
                template[field] = fingerprint
            ledger.require(before['tools']['history'] == ISSUED_TOOL_HISTORY
                           and ledger.canonical(dict(before['tools'], history=REPAIRED_TOOL_HISTORY))
                           == ledger.canonical(after['tools'])
                           and ledger.canonical(template) == ledger.canonical(after['template']),
                           'unreviewed tool or template behavior changed')
        if value['format'] in (FEEDBACK_RECORD, UPLOAD_RECORD, COMPOSER_RECORD):
            changed.add('chatkit')
        if value['format'] in (COSINE_RECORD, METEOR_RECORD):
            changed.add('evals')
        if value['format'] == AUTOMATION_RECORD:
            changed.add('agent_sessions')
        proofs = value['business']['live']['evidence_sha256']
        old = prior['business']['live']['evidence_sha256']
        required_proofs = old.keys() | {receipt}
        if value['format'] in (*SCOPED_BUSINESS_PREDECESSORS, EVAL_RUN_FROZEN_RANGE_RECORD, EVAL_RUN_ADMISSION_RECORD, EVAL_SCORE_RANGE_RECORD, CHAT_MEDIA_SOURCE_RECORD, MEDIAWIKI_LAG_RECORD, MEDIAWIKI_FULLTEXT_RECORD, CHATKIT_ATTACHMENT_PROJECTION_RECORD, CHATKIT_THREAD_METADATA_RECORD, CHAT_AUDIO_PARTS_RECORD, CACHED_BATCH_OUTPUT_RECORD, TEXT_PREFILL_HANDOFF_RECORD, SPEECH_REQUEST_SAMPLING_RECORD, LEGACY_TOOL_HISTORY_RECORD, CHAT_TOOL_HISTORY_ERRORS_RECORD, SPEECH_WEIGHT_UPLOAD_RECORD, FILE_EXPIRATION_RECORD, CHATKIT_COMMIT_RECORD, AMBIGUOUS_WRITE_RECORD, STORE_INITIALIZATION_RECORD, RESPONSES_BUDGET_RECORD, HOSTED_HISTORY_RECORD, CHATKIT_HISTORY_RECORD, FRAMING_RECORD, ASSET_MEMORY_RECORD, CHATKIT_LIMIT_RECORD, CHATKIT_DELEGATION_RECORD, ASYNC_POOL_RECORD, MEDIAWIKI_RECORD, CHATKIT_ADMISSION_RECORD, CHATKIT_QUOTE_RECORD, CHATKIT_SCHEMA_RECORD, WORKFLOW_PROGRAM_RECORD, WORKFLOW_MCP_RECORD, SPEECH_SELECTION_RECORD, PROMPT_VOICE_RECORD, WEB_PREVIEW_RECORD, MEDIA_DISCOVERY_RECORD):
            ledger.require(all(proofs.get(name) == digest for name, digest in old.items()),
                           'qualification changed historical receipts')
        if value['format'] == OVERLAP_DISCOVERY_RECORD:
            required_proofs.add('overlap-health.wire')
        ledger.require(prior['format'] == previous_format and
                       prior_digest == reviewed.get(prior['profile']) and
                       previous['added'] == ([added] if added else []) and
                       set(previous['capabilities']) == changed and
                       format_for(after, proofs) == value['format'] and
                       required_proofs == proofs.keys() and
                       all(proofs[k] == v for k,v in old.items() if k not in
                           ('configuration.wire','capabilities.json','core-after.wire',
                            'observation.json','result.json','cleanup.json','plan.json')) and
                       ledger.HASH.fullmatch(proofs[receipt]),
                       'qualification needs the issued profile and pending delivery handoff')
    elif value['format'] == TRANSLATOR_RECORD:
        proofs = value['business']['live']['evidence_sha256']
        old = prior['business']['live']['evidence_sha256']
        expected = dict(before['realtime'], translations=TRANSLATOR_CAPABILITY)
        ledger.require(prior['format'] == CODE_RECORD and
                       prior_digest == CODE_REVIEWED.get(prior['profile']) and
                       not previous['added'] and
                       set(previous['capabilities']) == {'protocol_source_sha256','realtime'} and
                       ledger.canonical(after['realtime']) == ledger.canonical(expected) and
                       format_for(after) == TRANSLATOR_RECORD and
                       old.keys() | {'translation-transport.json'} == proofs.keys() and
                       ledger.HASH.fullmatch(proofs['translation-transport.json']),
                       'translation qualification needs the issued predecessor and both transports')
    elif value['format'] == CODE_RECORD:
        proofs = value['business']['live']['evidence_sha256']
        old = prior['business']['live']['evidence_sha256']
        ledger.require(prior['format'] == SKILLS_RECORD and
                       prior_digest == SKILLS_REVIEWED.get(prior['profile']) and
                       previous['added'] == ['hosted_python'] and
                       set(previous['capabilities']) == {'protocol_source_sha256'} and
                       format_for(after) == CODE_RECORD and old.keys() | {'code-handoff.json'} == proofs.keys() and
                       ledger.HASH.fullmatch(proofs['code-handoff.json']),
                       'interpreter qualification requires the selected workspace record and SDK handoff')
    elif value['format'] == SKILLS_RECORD:
        proofs = value['business']['live']['evidence_sha256']
        old = prior['business']['live']['evidence_sha256']
        ledger.require(prior['format'] == ASSISTANTS_RECORD and
                       prior_digest == ASSISTANTS_REVIEWED.get(prior['profile']) and
                       previous['added'] == ['container_workspaces'] and
                       set(previous['capabilities']) == {'protocol_source_sha256'} and
                       format_for(after) == SKILLS_RECORD and
                       old.keys() | {'skill-handoff.json'} == proofs.keys() and
                       ledger.HASH.fullmatch(proofs['skill-handoff.json']),
                       'workspace qualification requires the released predecessor and skill handoff')
    elif value['format'] == ASSISTANTS_RECORD:
        proofs = value['business']['live']['evidence_sha256']
        old_proofs = prior['business']['live']['evidence_sha256']
        ledger.require(prior['format'] == TRANSLATION_RECORD and
                       prior_digest == TRANSLATION_REVIEWED.get(prior['profile']) and
                       previous['added'] == ['assistants'] and
                       set(previous['capabilities']) == {'protocol_source_sha256'} and
                       format_for(after) == ASSISTANTS_RECORD and
                       old_proofs.keys() | {'assistant-handoff.json'} == proofs.keys() and
                       ledger.HASH.fullmatch(proofs['assistant-handoff.json']),
                       'Assistants qualification requires the reviewed predecessor and SDK handoff')
    elif value['format'] == TRANSLATION_RECORD:
        proofs = value['business']['live']['evidence_sha256']
        old_proofs = prior['business']['live']['evidence_sha256']
        additions = {'translations.json', 'beta-conversation.json', 'beta-transcription.json'}
        ledger.require(prior['format'] == SUBAGENT_RECORD and
                       prior_digest in SUBAGENT_REVIEWED.get(prior['profile'], ()) and
                       previous['added'] == ['translations'] and
                       set(previous['capabilities']) == {'protocol_source_sha256'} and
                       format_for(after) == TRANSLATION_RECORD and
                       old_proofs.keys() | additions == proofs.keys() and
                       all(ledger.HASH.fullmatch(proofs[k]) for k in additions),
                       'translation qualification requires the reviewed predecessor and three SDK receipts')
    elif value['format'] == SUBAGENT_RECORD:
        proofs = value['business']['live']['evidence_sha256']
        old_proofs = prior['business']['live']['evidence_sha256']
        ledger.require(prior['format'] == MANAGED_TOOL_RECORD
                       and prior_digest == MANAGED_TOOL_REVIEWED.get(prior['profile'])
                       and previous['added'] == ['agent_session_subagents']
                       and set(previous['capabilities']) == {'protocol_source_sha256'}
                       and format_for(after) == SUBAGENT_RECORD
                       and old_proofs.keys() | {'subagent-handoff.json'} == proofs.keys()
                       and ledger.HASH.fullmatch(proofs['subagent-handoff.json']),
                       'subagent qualification requires the reviewed tool predecessor and a new child handoff')
    elif value['format'] == MANAGED_TOOL_RECORD:
        proofs = value['business']['live']['evidence_sha256']
        old_proofs = prior['business']['live']['evidence_sha256']
        ledger.require(prior['format'] == ARTIFACT_RECORD and
                       prior_digest == ARTIFACT_REVIEWED.get(prior['profile']) and
                       not previous['added'] and
                       set(previous['capabilities']) == {'protocol_source_sha256', 'agent_sessions'} and
                       format_for(after) == MANAGED_TOOL_RECORD and old_proofs.keys() <= proofs.keys() and
                       proofs['session-handoff.json'] != old_proofs['session-handoff.json'],
                       'managed tools require a qualified artifact predecessor and fresh tool handoff')
    elif value['format'] == ARTIFACT_RECORD:
        proofs = value['business']['live']['evidence_sha256']
        ledger.require(prior['format'] == WORKSPACE_RECORD and
                       prior_digest in WORKSPACE_REVIEWED.get(prior['profile'], ()) and
                       previous['added'] == ['agent_session_artifacts'] and
                       set(previous['capabilities']) == {'protocol_source_sha256'} and
                       format_for(after) == ARTIFACT_RECORD and
                       set(prior['business']['live']['evidence_sha256']) <= set(proofs) and
                       proofs['session-handoff.json'] != prior['business']['live']['evidence_sha256']['session-handoff.json'],
                       'artifacts require the qualified workspace and a fresh file handoff')
    elif workspace:
        proofs = value['business']['live']['evidence_sha256']
        ledger.require(prior['format'] == ENVIRONMENT_RECORD and
                       prior_digest == ENVIRONMENT_REVIEWED.get(prior['profile']) and
                       previous['added'] == ['agent_environments'] and
                       set(previous['capabilities']) == {'protocol_source_sha256', 'agent_sessions'} and
                       format_for(after) == WORKSPACE_RECORD and
                       ledger.canonical(before['agent_sessions']) == ledger.canonical(OAUTH_SESSION) and
                       {'oauth-handoff.json', 'vault-handoff.json', 'registration.json',
                        'interruption.json', 'session-handoff.json'} <= proofs.keys() and
                       proofs['session-handoff.json'] != prior['business']['live']['evidence_sha256']['session-handoff.json'],
                       'workspace requires the reviewed template predecessor and a new session handoff')
    elif templates:
        evidence = value['business']['live']['evidence_sha256']
        ledger.require(prior['format'] == OAUTH_RECORD and prior_digest == OAUTH_REVIEWED.get(prior['profile'])
                       and previous['added'] == ['agent_environment_templates', 'agent_session_traces']
                       and set(previous['capabilities']) == {'protocol_source_sha256'}
                       and format_for(after) == ENVIRONMENT_RECORD
                       and {'oauth-handoff.json', 'vault-handoff.json', 'session-handoff.json',
                            'registration.json', 'interruption.json'} <= evidence.keys()
                       and evidence['session-handoff.json'] != prior['business']['live']['evidence_sha256']['session-handoff.json'],
                       'templates and traces need the reviewed OAuth predecessor and a fresh cross-capacity handoff')
    elif oauth:
        ledger.require(prior['format'] == VAULT_RECORD and
                       prior_digest == VAULT_REVIEWED.get(prior['profile']) and
                       not previous['added'] and
                       set(previous['capabilities']) == {'protocol_source_sha256', 'agent_sessions'} and
                       format_for(after) == OAUTH_RECORD and
                       {'oauth-handoff.json', 'vault-handoff.json', 'session-handoff.json',
                        'registration.json', 'interruption.json'} <= value['business']['live']['evidence_sha256'].keys(),
                       'OAuth qualification requires the accepted Vault predecessor and actual renewal')
    elif vault:
        ledger.require(prior['format'] == SESSION_RECORD and
                       prior_digest == SESSION_REVIEWED.get(prior['profile']) and
                       previous['added'] == ['agent_vaults'] and
                       set(previous['capabilities']) == {'protocol_source_sha256', 'agent_sessions'} and
                       format_for(after) == VAULT_RECORD and
                       {'vault-handoff.json', 'session-handoff.json', 'registration.json',
                        'interruption.json'} <= value['business']['live']['evidence_sha256'].keys(),
                       'Vault qualification needs the accepted session and real credential handoff')
    elif registration:
        ledger.require(prior['format'] == AGENT_RECORD_FORMAT and
                       prior_digest == REFRESH_REVIEWED.get(prior['profile']) and
                       previous['added'] == ['agent_registration'] and
                       set(previous['capabilities']) == {'protocol_source_sha256'} and
                       value['capabilities']['agent_registration'] == REGISTRATION_CAPABILITY and
                       {'interruption.json','registration.json'} <=
                       value['business']['live']['evidence_sha256'].keys(),
                       'registration must extend the qualified recovery and SDK business')
    elif session:
        ledger.require(prior['format'] == REGISTRATION_RECORD and
                       prior_digest == REGISTRATION_REVIEWED.get(prior['profile']) and
                       previous['added'] == ['agent_sessions'] and
                       set(previous['capabilities']) == {'protocol_source_sha256'} and
                       after['agent_sessions'] == SESSION_CAPABILITY and
                       {'session-handoff.json','registration.json','interruption.json'} <=
                       value['business']['live']['evidence_sha256'].keys(),
                       'session qualification needs retained registration, recovery and a real handoff')
    elif refresh:
        ledger.require(prior_digest == AGENT_REVIEWED.get(prior['profile']) and
                       not previous['added'] and
                       set(previous['capabilities']) == {'protocol_source_sha256'},
                       'requalification must preserve the reviewed agent capabilities')
    elif revision:
        ledger.require(prior['format'] == (BETA_RECORD_FORMAT if agent else RECORD_FORMAT),
                       'new Responses qualification requires its accepted predecessor')
    if revision:
        previous['live'] = prior['business']['live']
    if agent and not refresh:
        original = dict(after['responses'])
        original.pop('multi_agent')
        ledger.require(original == before['responses'], 'unreviewed Responses capability difference')
        del previous['capabilities']['responses']
    envelope = dict(format=AGENT_REFRESH if refresh else REUSE_FORMAT[value['format']])
    if value['format'] in SEPARATE_HISTORY_RECORDS:
        # Prior releases already compressed their history. Keep those signed
        # bytes once and compress only this release's reconstruction fields.
        envelope['history'] = previous.pop('reused_business')
    envelope['previous'] = codec.pack(previous)
    return envelope


def previous_record(value):
    reuse = value['reused_business']
    separate_history = value['format'] in SEPARATE_HISTORY_RECORDS
    ledger.keys(reuse, ('format', 'previous', 'history') if separate_history else ('format', 'previous'))
    agent = value['format'] == AGENT_RECORD_FORMAT
    refresh = agent and reuse['format'] == AGENT_REFRESH
    registration = value['format'] == REGISTRATION_RECORD
    session = value['format'] == SESSION_RECORD
    revision = value['format'] in REUSE_FORMAT and value['format'] != RECORD_FORMAT
    ledger.require(refresh or reuse['format'] == REUSE_FORMAT.get(value['format']),
                   'incorrect Live qualification source')
    previous = codec.unpack(reuse['previous'])
    if separate_history:
        history_format, history_keys = {
            CHATKIT_IMAGE_DOMAINS_RETAINED_RECORD: (REALTIME_CREDENTIAL_RETAINED_FORMAT, ('format', 'previous', 'history')),
            REALTIME_CREDENTIAL_RETAINED_RECORD: (WORD_AUDIO_RETAINED_FORMAT, ('format', 'previous', 'history')),
            WORD_AUDIO_RETAINED_RECORD: (CHATKIT_SCOPE_RETAINED_FORMAT, ('format', 'previous', 'history')),
            CHATKIT_SCOPE_RETAINED_RECORD: (CHATKIT_STATUS_RETAINED_FORMAT, ('format', 'previous', 'history')),
            CHATKIT_STATUS_RETAINED_RECORD: (EVAL_LABEL_RETAINED_FORMAT, ('format', 'previous', 'history')),
            EVAL_LABEL_RETAINED_RECORD: (EVAL_RUN_ADMISSION_FORMAT, ('format', 'previous', 'history')),
            CHATKIT_IMAGE_DOMAINS_PRIMARY_RECORD: (REALTIME_CREDENTIAL_PRIMARY_FORMAT, ('format', 'previous', 'history')),
            REALTIME_CREDENTIAL_PRIMARY_RECORD: (WORD_AUDIO_PRIMARY_FORMAT, ('format', 'previous', 'history')),
            WORD_AUDIO_PRIMARY_RECORD: (CHATKIT_SCOPE_PRIMARY_FORMAT, ('format', 'previous', 'history')),
            CHATKIT_SCOPE_PRIMARY_RECORD: (CHATKIT_STATUS_PRIMARY_FORMAT, ('format', 'previous', 'history')),
            CHATKIT_STATUS_PRIMARY_RECORD: (EVAL_LABEL_PRIMARY_FORMAT, ('format', 'previous', 'history')),
            EVAL_LABEL_PRIMARY_RECORD: (EVAL_RUN_FROZEN_RANGE_FORMAT, ('format', 'previous', 'history')),
            EVAL_RUN_FROZEN_RANGE_RECORD: (EVAL_RUN_ADMISSION_FORMAT, ('format', 'previous', 'history')),
            EVAL_RUN_ADMISSION_RECORD: (EVAL_SCORE_RANGE_FORMAT, ('format', 'previous', 'history')),
            EVAL_SCORE_RANGE_RECORD: (CHAT_MEDIA_SOURCE_FORMAT, ('format', 'previous', 'history')),
            CHAT_MEDIA_SOURCE_RECORD: (MEDIAWIKI_LAG_FORMAT, ('format', 'previous', 'history')),
            MEDIAWIKI_LAG_RECORD: (MEDIAWIKI_FULLTEXT_FORMAT, ('format', 'previous', 'history')),
            MEDIAWIKI_FULLTEXT_RECORD: (CHATKIT_ATTACHMENT_PROJECTION_FORMAT, ('format', 'previous', 'history')),
            CHATKIT_ATTACHMENT_PROJECTION_RECORD: (CHATKIT_THREAD_METADATA_FORMAT, ('format', 'previous', 'history')),
            CHATKIT_THREAD_METADATA_RECORD: (CHAT_AUDIO_PARTS_FORMAT, ('format', 'previous', 'history')),
            CHAT_AUDIO_PARTS_RECORD: (CACHED_BATCH_OUTPUT_FORMAT, ('format', 'previous', 'history')),
            CACHED_BATCH_OUTPUT_RECORD: (TEXT_PREFILL_HANDOFF_FORMAT, ('format', 'previous', 'history')),
            TEXT_PREFILL_HANDOFF_RECORD: (SPEECH_REQUEST_SAMPLING_FORMAT, ('format', 'previous', 'history')),
            SPEECH_REQUEST_SAMPLING_RECORD: (LEGACY_TOOL_HISTORY_FORMAT, ('format', 'previous', 'history')),
            LEGACY_TOOL_HISTORY_RECORD: (CHAT_TOOL_HISTORY_ERRORS_FORMAT, ('format', 'previous', 'history')),
            CHAT_TOOL_HISTORY_ERRORS_RECORD: (SPEECH_WEIGHT_UPLOAD_FORMAT, ('format', 'previous', 'history')),
            SPEECH_WEIGHT_UPLOAD_RECORD: (FILE_EXPIRATION_FORMAT, ('format', 'previous', 'history')),
            FILE_EXPIRATION_RECORD: (CHATKIT_COMMIT_FORMAT, ('format', 'previous', 'history')),
            CHATKIT_COMMIT_RECORD: (AMBIGUOUS_WRITE_FORMAT, ('format', 'previous', 'history')),
            AMBIGUOUS_WRITE_RECORD: (STORE_INITIALIZATION_FORMAT, ('format', 'previous', 'history')),
            STORE_INITIALIZATION_RECORD: (RESPONSES_BUDGET_FORMAT, ('format', 'previous', 'history')),
            RESPONSES_BUDGET_RECORD: (HOSTED_HISTORY_FORMAT, ('format', 'previous', 'history')),
            HOSTED_HISTORY_RECORD: (CHATKIT_HISTORY_FORMAT, ('format', 'previous', 'history')),
            CHATKIT_HISTORY_RECORD: (FRAMING_FORMAT, ('format', 'previous', 'history')),
            FRAMING_RECORD: (ASSET_MEMORY_FORMAT, ('format', 'previous', 'history')),
            ASSET_MEMORY_RECORD: (CHATKIT_LIMIT_FORMAT, ('format', 'previous', 'history')),
            CHATKIT_LIMIT_RECORD: (CHATKIT_DELEGATION_FORMAT, ('format', 'previous', 'history')),
            CHATKIT_DELEGATION_RECORD: (ASYNC_POOL_FORMAT, ('format', 'previous', 'history')),
            ASYNC_POOL_RECORD: (MEDIAWIKI_FORMAT, ('format', 'previous', 'history')),
            MEDIAWIKI_RECORD: (CHATKIT_ADMISSION_FORMAT, ('format', 'previous', 'history')),
            CHATKIT_ADMISSION_RECORD: (CHATKIT_QUOTE_FORMAT, ('format', 'previous', 'history')),
            CHATKIT_QUOTE_RECORD: (CHATKIT_SCHEMA_FORMAT, ('format', 'previous', 'history')),
            CHATKIT_SCHEMA_RECORD: (WORKFLOW_PROGRAM_FORMAT, ('format', 'previous', 'history')),
            WORKFLOW_PROGRAM_RECORD: (WORKFLOW_MCP_FORMAT, ('format', 'previous', 'history')),
            WORKFLOW_MCP_RECORD: (SPEECH_SELECTION_FORMAT, ('format', 'previous', 'history')),
            SPEECH_SELECTION_RECORD: (PROMPT_VOICE_FORMAT, ('format', 'previous', 'history')),
            PROMPT_VOICE_RECORD: (WEB_PREVIEW_FORMAT, ('format', 'previous', 'history')),
            WEB_PREVIEW_RECORD: (MEDIA_DISCOVERY_FORMAT, ('format', 'previous', 'history')),
            MEDIA_DISCOVERY_RECORD: (OUTBOUND_SIP_FORMAT, ('format', 'previous', 'history')),
            OUTBOUND_SIP_RECORD: (TRANSCRIPTION_CREDENTIAL_FORMAT, ('format', 'previous', 'history')),
            TRANSCRIPTION_CREDENTIAL_RECORD: (VECTOR_BATCH_FORMAT, ('format', 'previous', 'history')),
            VECTOR_BATCH_RECORD: (HOSTED_SKILL_FORMAT, ('format', 'previous', 'history')),
            HOSTED_SKILL_RECORD: (VECTOR_FILE_HANDOFF_FORMAT, ('format', 'previous', 'history')),
            VECTOR_FILE_HANDOFF_RECORD: (VAULT_NAME_FORMAT, ('format', 'previous', 'history')),
            VAULT_NAME_RECORD: (VAULT_METADATA_FORMAT, ('format', 'previous', 'history')),
            VAULT_METADATA_RECORD: (METADATA_FILTER_FORMAT, ('format', 'previous', 'history')),
            METADATA_FILTER_RECORD: (CHATKIT_TICKET_FORMAT, ('format', 'previous', 'history')),
            CHATKIT_TICKET_RECORD: (GRAPHICS_FORMAT, ('format', 'previous', 'history')),
            GRAPHICS_RECORD: (VECTOR_EXPIRATION_FORMAT, ('format', 'previous', 'history')),
            VECTOR_EXPIRATION_RECORD: (ENVIRONMENT_FILE_PAGE_FORMAT, ('format', 'previous', 'history')),
            ENVIRONMENT_FILE_PAGE_RECORD: (VOICE_DELETION_FORMAT, ('format', 'previous', 'history')),
            VOICE_DELETION_RECORD: (VECTOR_INGESTION_FORMAT, ('format', 'previous', 'history')),
            VECTOR_INGESTION_RECORD: (STORE_VIEWS_FORMAT, ('format', 'previous', 'history')),
            STORE_VIEWS_RECORD: (COMPLETION_LIMIT_FORMAT, ('format', 'previous', 'history')),
            COMPLETION_LIMIT_RECORD: (PROJECTION_FORMAT, ('format', 'previous', 'history')),
            PROJECTION_RECORD: (PRODUCER_FORMAT, ('format', 'previous', 'history')),
            PRODUCER_RECORD: (OVERLAP_DISCOVERY_FORMAT, ('format', 'previous', 'history')),
            OVERLAP_DISCOVERY_RECORD: (STREAM_TEXT_FORMAT, ('format', 'previous', 'history')),
            STREAM_TEXT_RECORD: (WEB_PROVIDER_FORMAT, ('format', 'previous', 'history')),
            WEB_PROVIDER_RECORD: (BATCH_CANCEL_FORMAT, ('format', 'previous', 'history')),
            BATCH_CANCEL_RECORD: (DIAGNOSTIC_OUTPUT_FORMAT, ('format', 'previous', 'history')),
            DIAGNOSTIC_OUTPUT_RECORD: (UPLOAD_COMPLETION_FORMAT, ('format', 'previous', 'history')),
            UPLOAD_COMPLETION_RECORD: (PENDING_BROWSER_FORMAT, ('format', 'previous', 'history')),
            PENDING_BROWSER_RECORD: (ASSET_RETRIEVAL_FORMAT, ('format', 'previous', 'history')),
            ASSET_RETRIEVAL_RECORD: (CURSOR_PAGE_FORMAT, ('format', 'previous', 'history')),
            CURSOR_PAGE_RECORD: (AGENT_TURN_CACHE_FORMAT, ('format', 'previous', 'history')),
            AGENT_TURN_CACHE_RECORD: (RECORDING_DOWNLOAD_FORMAT, ('format', 'previous', 'history')),
            RECORDING_DOWNLOAD_RECORD: (NODE_SDK_FORMAT, ('format', 'previous', 'history')),
            NODE_SDK_RECORD: (PROGRAM_SDK_FORMAT, ('format', 'previous', 'history')),
            PROGRAM_SDK_RECORD: (COMPACT_MEDIA_FORMAT, ('format', 'previous', 'history')),
            COMPACT_MEDIA_RECORD: (MCP_ERROR_FORMAT, ('format', 'previous', 'history')),
            COMPACT_WINDOW_RECORD: (MCP_ERROR_FORMAT, ('format', 'previous', 'history')),
            MCP_ERROR_RECORD: (CACHE_RETENTION_FORMAT, ('format', 'previous', 'history')),
            CACHE_RETENTION_RECORD: (LAYER_FORMAT, ('format', 'previous', 'history')),
            LAYER_RECORD: (INTERRUPTED_RETRY_FORMAT, ('format', 'previous', 'history')),
            INTERRUPTED_RETRY_RECORD: (GRID_FORMAT, ('format', 'previous', 'history')),
            GRID_RECORD: (FORK_FORMAT, ('format', 'previous', 'history')),
            FORK_RECORD: (CLIENT_SHELL_FORMAT, ('format', 'previous', 'history')),
            CLIENT_SHELL_RECORD: (PATCH_FORMAT, ('format', 'previous', 'history')),
            PATCH_RECORD: (LOCAL_SHELL_FORMAT, ('format', 'previous', 'history')),
            LOCAL_SHELL_RECORD: (APPROVAL_IDS_FORMAT, ('format', 'previous', 'history')),
            APPROVAL_IDS_RECORD: (COMPACT_FORMAT, ('format', 'previous', 'history')),
            COMPACT_RECORD: (PARTS_FORMAT, ('format', 'previous', 'history')),
            PARTS_RECORD: (NULL_HISTORY_FORMAT, ('format', 'previous', 'history')),
            NULL_HISTORY_RECORD: (TOOL_MAP_FORMAT, ('format', 'previous', 'history')),
            TOOL_MAP_RECORD: (REGION_FORMAT, ('format', 'previous', 'history')),
            REGION_RECORD: (VIDEO_CLIP_FORMAT, ('format', 'previous', 'history')),
            VIDEO_CLIP_RECORD: (RESPONSE_FAILURE_FORMAT, ('format', 'previous', 'history')),
            RESPONSE_FAILURE_RECORD: (EVAL_CANCEL_FORMAT, ('format', 'previous', 'history')),
            EVAL_CANCEL_RECORD: (FRAME_FORMAT, ('format', 'previous', 'history')),
            FRAME_RECORD: (VISUAL_ANSWER_FORMAT, ('format', 'previous', 'history')),
            VISUAL_ANSWER_RECORD: (MEDIA_HANDOFF_FORMAT, ('format', 'previous', 'history')),
            MEDIA_HANDOFF_RECORD: (SESSION_CONTROL_FORMAT, ('format', 'previous', 'history')),
            SESSION_CONTROL_RECORD: (CHATKIT_WIDGET_FORMAT, ('format', 'previous', 'history')),
            CHATKIT_WIDGET_RECORD: (CHATKIT_IMAGE_FORMAT, ('format', 'previous', 'history')),
            CHATKIT_IMAGE_RECORD: (CHATKIT_WORKFLOW_FORMAT, ('format', 'previous', 'history')),
            CHATKIT_WORKFLOW_RECORD: (CHATKIT_GENERATION_FORMAT, ('format', 'previous', 'history')),
            CHATKIT_GENERATION_RECORD: (CHATKIT_BROWSER_FORMAT, ('format', 'previous', 'history')),
            CHATKIT_BROWSER_RECORD: (CHATKIT_ACTIONS_FORMAT, ('format', 'previous', 'history')),
            CHATKIT_ACTIONS_RECORD: (CHATKIT_RETRY_FORMAT, ('format', 'previous', 'history')),
            CHATKIT_RETRY_RECORD: (STORED_REFUSAL_FORMAT, ('format', 'previous', 'history')),
            STORED_REFUSAL_RECORD: (TYPED_HISTORY_FORMAT, ('format', 'previous', 'history')),
            TYPED_HISTORY_RECORD: (TRACK_FORMAT, ('format', 'previous', 'history')),
            TRACK_RECORD: (CHARACTER_FORMAT, ('format', 'previous', 'history')),
            CHARACTER_RECORD: (COMPOSER_FORMAT, ('format', 'previous', 'history')),
            COMPOSER_RECORD: (PAGINATION_FORMAT, ('format', 'previous', 'history')),
            PAGINATION_RECORD: (UPLOAD_FORMAT, ('format', 'previous', 'history')),
            UPLOAD_RECORD: (FEEDBACK_FORMAT, ('format', 'previous', 'history')),
            FEEDBACK_RECORD: (METEOR_FORMAT, ('format', 'previous', 'history')),
            METEOR_RECORD: (HISTORY_FORMAT, ('format', 'previous', 'history')),
            HISTORY_RECORD: (SAFETY_FORMAT, ('format', 'previous', 'history')),
            SAFETY_RECORD: (COSINE_FORMAT, ('format', 'previous', 'history')),
            COSINE_RECORD: (EVAL_FORMAT, ('format', 'previous')),
        }[value['format']]
        ledger.require('reused_business' not in previous and
                       type(reuse['history']) is dict and
                       reuse['history'].get('format') == history_format,
                       'unexpected issued predecessor history')
        ledger.keys(reuse['history'], history_keys)
        previous['reused_business'] = reuse['history']
    fields = (*METADATA, 'engine', 'ctimes', 'capabilities', 'added')
    ledger.keys(previous, (*fields, 'live') if revision else fields)
    original = copy.deepcopy(value)
    original.update({k: previous[k] for k in METADATA})
    original['identity'].update(previous['engine'])
    if value['format'] == PROMPT_VOICE_RECORD:
        original['identity'].pop('native_tts_design')
        original['business'].pop('prompt_voice')
    for name, ctime in previous['ctimes'].items():
        original['identity']['model_assets'][name]['ctime_ns'] = ctime
    for name in previous['added']:
        del original['capabilities'][name]
    original['capabilities'].update(previous['capabilities'])
    if agent and not refresh:
        del original['capabilities']['responses']['multi_agent']
    if registration:
        from tools.serve_recovery import profile_duplex_reuse
        original['business']['realtime_duplex'] = profile_duplex_reuse.unpack_text(
            original['business']['realtime_duplex'])
    if revision:
        original['business']['live'] = previous['live']
    else:
        del original['business']['live']
    return original


def validate(value, *, on_verified_predecessor=None):
    from tools.serve_recovery import profile_evidence, profile_trace_reuse
    if value['format'] in (*SCOPED_BUSINESS_PREDECESSORS, EVAL_RUN_FROZEN_RANGE_RECORD, EVAL_RUN_ADMISSION_RECORD, EVAL_SCORE_RANGE_RECORD, CHAT_MEDIA_SOURCE_RECORD, MEDIAWIKI_LAG_RECORD, MEDIAWIKI_FULLTEXT_RECORD, CHATKIT_ATTACHMENT_PROJECTION_RECORD, CHATKIT_THREAD_METADATA_RECORD, CHAT_AUDIO_PARTS_RECORD, CACHED_BATCH_OUTPUT_RECORD, TEXT_PREFILL_HANDOFF_RECORD, SPEECH_REQUEST_SAMPLING_RECORD, LEGACY_TOOL_HISTORY_RECORD, CHAT_TOOL_HISTORY_ERRORS_RECORD, SPEECH_WEIGHT_UPLOAD_RECORD, FILE_EXPIRATION_RECORD, CHATKIT_COMMIT_RECORD, AMBIGUOUS_WRITE_RECORD, STORE_INITIALIZATION_RECORD, RESPONSES_BUDGET_RECORD, HOSTED_HISTORY_RECORD, CHATKIT_HISTORY_RECORD, FRAMING_RECORD, ASSET_MEMORY_RECORD, CHATKIT_LIMIT_RECORD, CHATKIT_DELEGATION_RECORD, ASYNC_POOL_RECORD, MEDIAWIKI_RECORD, CHATKIT_ADMISSION_RECORD, CHATKIT_QUOTE_RECORD, CHATKIT_SCHEMA_RECORD, WORKFLOW_PROGRAM_RECORD, WORKFLOW_MCP_RECORD, SPEECH_SELECTION_RECORD, PROMPT_VOICE_RECORD, WEB_PREVIEW_RECORD, MEDIA_DISCOVERY_RECORD, OUTBOUND_SIP_RECORD, TRANSCRIPTION_CREDENTIAL_RECORD, VECTOR_BATCH_RECORD, HOSTED_SKILL_RECORD, VECTOR_FILE_HANDOFF_RECORD, VAULT_NAME_RECORD, VAULT_METADATA_RECORD, METADATA_FILTER_RECORD, CHATKIT_TICKET_RECORD, GRAPHICS_RECORD, VECTOR_EXPIRATION_RECORD, ENVIRONMENT_FILE_PAGE_RECORD, VOICE_DELETION_RECORD, VECTOR_INGESTION_RECORD, STORE_VIEWS_RECORD, COMPLETION_LIMIT_RECORD, PROJECTION_RECORD, PRODUCER_RECORD, OVERLAP_DISCOVERY_RECORD, STREAM_TEXT_RECORD, WEB_PROVIDER_RECORD, BATCH_CANCEL_RECORD, DIAGNOSTIC_OUTPUT_RECORD, UPLOAD_COMPLETION_RECORD, PENDING_BROWSER_RECORD, ASSET_RETRIEVAL_RECORD, CURSOR_PAGE_RECORD, AGENT_TURN_CACHE_RECORD, RECORDING_DOWNLOAD_RECORD, NODE_SDK_RECORD, PROGRAM_SDK_RECORD, COMPACT_MEDIA_RECORD, COMPACT_WINDOW_RECORD, MCP_ERROR_RECORD, CACHE_RETENTION_RECORD, LAYER_RECORD, INTERRUPTED_RETRY_RECORD, GRID_RECORD, FORK_RECORD, CLIENT_SHELL_RECORD, PATCH_RECORD, LOCAL_SHELL_RECORD, APPROVAL_IDS_RECORD, COMPACT_RECORD, PARTS_RECORD, NULL_HISTORY_RECORD, TOOL_MAP_RECORD, REGION_RECORD, VIDEO_CLIP_RECORD, RESPONSE_FAILURE_RECORD, EVAL_CANCEL_RECORD, FRAME_RECORD, VISUAL_ANSWER_RECORD, MEDIA_HANDOFF_RECORD, SESSION_CONTROL_RECORD, CHATKIT_WIDGET_RECORD, CHATKIT_IMAGE_RECORD, CHATKIT_WORKFLOW_RECORD, CHATKIT_GENERATION_RECORD, CHATKIT_BROWSER_RECORD, CHATKIT_ACTIONS_RECORD, CHATKIT_RETRY_RECORD, STORED_REFUSAL_RECORD, TYPED_HISTORY_RECORD, TRACK_RECORD, CHARACTER_RECORD, COMPOSER_RECORD, PAGINATION_RECORD, UPLOAD_RECORD, FEEDBACK_RECORD, METEOR_RECORD, HISTORY_RECORD, SAFETY_RECORD, COSINE_RECORD, EVAL_RECORD, CHATKIT_RECORD, PREPARATION_RECORD, HOSTED_LIFECYCLE_RECORD, WEBHOOK_RECORD, AUTOMATION_RECORD):
        current, previous = {
            CHATKIT_IMAGE_DOMAINS_RETAINED_RECORD: (CHATKIT_IMAGE_DOMAINS_RETAINED_REVIEWED, REALTIME_CREDENTIAL_RETAINED_REVIEWED),
            REALTIME_CREDENTIAL_RETAINED_RECORD: (REALTIME_CREDENTIAL_RETAINED_REVIEWED, WORD_AUDIO_RETAINED_REVIEWED),
            WORD_AUDIO_RETAINED_RECORD: (WORD_AUDIO_RETAINED_REVIEWED, CHATKIT_SCOPE_RETAINED_REVIEWED),
            CHATKIT_SCOPE_RETAINED_RECORD: (CHATKIT_SCOPE_RETAINED_REVIEWED, CHATKIT_STATUS_RETAINED_REVIEWED),
            CHATKIT_STATUS_RETAINED_RECORD: (CHATKIT_STATUS_RETAINED_REVIEWED, EVAL_LABEL_RETAINED_REVIEWED),
            EVAL_LABEL_RETAINED_RECORD: (EVAL_LABEL_RETAINED_REVIEWED, EVAL_RUN_ADMISSION_REVIEWED),
            CHATKIT_IMAGE_DOMAINS_PRIMARY_RECORD: (CHATKIT_IMAGE_DOMAINS_PRIMARY_REVIEWED, REALTIME_CREDENTIAL_PRIMARY_REVIEWED),
            REALTIME_CREDENTIAL_PRIMARY_RECORD: (REALTIME_CREDENTIAL_PRIMARY_REVIEWED, WORD_AUDIO_PRIMARY_REVIEWED),
            WORD_AUDIO_PRIMARY_RECORD: (WORD_AUDIO_PRIMARY_REVIEWED, CHATKIT_SCOPE_PRIMARY_REVIEWED),
            CHATKIT_SCOPE_PRIMARY_RECORD: (CHATKIT_SCOPE_PRIMARY_REVIEWED, CHATKIT_STATUS_PRIMARY_REVIEWED),
            CHATKIT_STATUS_PRIMARY_RECORD: (CHATKIT_STATUS_PRIMARY_REVIEWED, EVAL_LABEL_PRIMARY_REVIEWED),
            EVAL_LABEL_PRIMARY_RECORD: (EVAL_LABEL_PRIMARY_REVIEWED, EVAL_RUN_FROZEN_RANGE_REVIEWED),
            EVAL_RUN_FROZEN_RANGE_RECORD: (EVAL_RUN_FROZEN_RANGE_REVIEWED, EVAL_RUN_ADMISSION_REVIEWED),
            EVAL_RUN_ADMISSION_RECORD: (EVAL_RUN_ADMISSION_REVIEWED, EVAL_SCORE_RANGE_REVIEWED),
            EVAL_SCORE_RANGE_RECORD: (EVAL_SCORE_RANGE_REVIEWED, CHAT_MEDIA_SOURCE_REVIEWED),
            CHAT_MEDIA_SOURCE_RECORD: (CHAT_MEDIA_SOURCE_REVIEWED, MEDIAWIKI_LAG_REVIEWED),
            MEDIAWIKI_LAG_RECORD: (MEDIAWIKI_LAG_REVIEWED, MEDIAWIKI_FULLTEXT_REVIEWED),
            MEDIAWIKI_FULLTEXT_RECORD: (MEDIAWIKI_FULLTEXT_REVIEWED, CHATKIT_ATTACHMENT_PROJECTION_REVIEWED),
            CHATKIT_ATTACHMENT_PROJECTION_RECORD: (CHATKIT_ATTACHMENT_PROJECTION_REVIEWED, CHATKIT_THREAD_METADATA_REVIEWED),
            CHATKIT_THREAD_METADATA_RECORD: (CHATKIT_THREAD_METADATA_REVIEWED, CHAT_AUDIO_PARTS_REVIEWED),
            CHAT_AUDIO_PARTS_RECORD: (CHAT_AUDIO_PARTS_REVIEWED, CACHED_BATCH_OUTPUT_REVIEWED),
            CACHED_BATCH_OUTPUT_RECORD: (CACHED_BATCH_OUTPUT_REVIEWED, TEXT_PREFILL_HANDOFF_REVIEWED),
            TEXT_PREFILL_HANDOFF_RECORD: (TEXT_PREFILL_HANDOFF_REVIEWED, SPEECH_REQUEST_SAMPLING_REVIEWED),
            SPEECH_REQUEST_SAMPLING_RECORD: (SPEECH_REQUEST_SAMPLING_REVIEWED, LEGACY_TOOL_HISTORY_REVIEWED),
            LEGACY_TOOL_HISTORY_RECORD: (LEGACY_TOOL_HISTORY_REVIEWED, CHAT_TOOL_HISTORY_ERRORS_REVIEWED),
            CHAT_TOOL_HISTORY_ERRORS_RECORD: (CHAT_TOOL_HISTORY_ERRORS_REVIEWED, SPEECH_WEIGHT_UPLOAD_REVIEWED),
            SPEECH_WEIGHT_UPLOAD_RECORD: (SPEECH_WEIGHT_UPLOAD_REVIEWED, FILE_EXPIRATION_REVIEWED),
            FILE_EXPIRATION_RECORD: (FILE_EXPIRATION_REVIEWED, CHATKIT_COMMIT_REVIEWED),
            CHATKIT_COMMIT_RECORD: (CHATKIT_COMMIT_REVIEWED, AMBIGUOUS_WRITE_REVIEWED),
            AMBIGUOUS_WRITE_RECORD: (AMBIGUOUS_WRITE_REVIEWED, STORE_INITIALIZATION_REVIEWED),
            STORE_INITIALIZATION_RECORD: (STORE_INITIALIZATION_REVIEWED, RESPONSES_BUDGET_REVIEWED),
            RESPONSES_BUDGET_RECORD: (RESPONSES_BUDGET_REVIEWED, HOSTED_HISTORY_REVIEWED),
            HOSTED_HISTORY_RECORD: (HOSTED_HISTORY_REVIEWED, CHATKIT_HISTORY_REVIEWED),
            CHATKIT_HISTORY_RECORD: (CHATKIT_HISTORY_REVIEWED, FRAMING_REVIEWED),
            FRAMING_RECORD: (FRAMING_REVIEWED, ASSET_MEMORY_REVIEWED),
            ASSET_MEMORY_RECORD: (ASSET_MEMORY_REVIEWED, CHATKIT_LIMIT_REVIEWED),
            CHATKIT_LIMIT_RECORD: (CHATKIT_LIMIT_REVIEWED, CHATKIT_DELEGATION_REVIEWED),
            CHATKIT_DELEGATION_RECORD: (CHATKIT_DELEGATION_REVIEWED, ASYNC_POOL_REVIEWED),
            ASYNC_POOL_RECORD: (ASYNC_POOL_REVIEWED, MEDIAWIKI_REVIEWED),
            MEDIAWIKI_RECORD: (MEDIAWIKI_REVIEWED, CHATKIT_ADMISSION_REVIEWED),
            CHATKIT_ADMISSION_RECORD: (CHATKIT_ADMISSION_REVIEWED, CHATKIT_QUOTE_REVIEWED),
            CHATKIT_QUOTE_RECORD: (CHATKIT_QUOTE_REVIEWED, CHATKIT_SCHEMA_REVIEWED),
            CHATKIT_SCHEMA_RECORD: (CHATKIT_SCHEMA_REVIEWED, WORKFLOW_PROGRAM_REVIEWED),
            WORKFLOW_PROGRAM_RECORD: (WORKFLOW_PROGRAM_REVIEWED, WORKFLOW_MCP_REVIEWED),
            WORKFLOW_MCP_RECORD: (WORKFLOW_MCP_REVIEWED, SPEECH_SELECTION_REVIEWED),
            SPEECH_SELECTION_RECORD: (SPEECH_SELECTION_REVIEWED, PROMPT_VOICE_REVIEWED),
            PROMPT_VOICE_RECORD: (PROMPT_VOICE_REVIEWED, WEB_PREVIEW_REVIEWED),
            WEB_PREVIEW_RECORD: (WEB_PREVIEW_REVIEWED, MEDIA_DISCOVERY_REVIEWED),
            MEDIA_DISCOVERY_RECORD: (MEDIA_DISCOVERY_REVIEWED, OUTBOUND_SIP_REVIEWED),
            OUTBOUND_SIP_RECORD: (OUTBOUND_SIP_REVIEWED, TRANSCRIPTION_CREDENTIAL_REVIEWED),
            TRANSCRIPTION_CREDENTIAL_RECORD: (TRANSCRIPTION_CREDENTIAL_REVIEWED, VECTOR_BATCH_REVIEWED),
            VECTOR_BATCH_RECORD: (VECTOR_BATCH_REVIEWED, HOSTED_SKILL_REVIEWED),
            HOSTED_SKILL_RECORD: (HOSTED_SKILL_REVIEWED, VECTOR_FILE_HANDOFF_REVIEWED),
            VECTOR_FILE_HANDOFF_RECORD: (VECTOR_FILE_HANDOFF_REVIEWED, VAULT_NAME_REVIEWED),
            VAULT_NAME_RECORD: (VAULT_NAME_REVIEWED, VAULT_METADATA_REVIEWED),
            VAULT_METADATA_RECORD: (VAULT_METADATA_REVIEWED, METADATA_FILTER_REVIEWED),
            METADATA_FILTER_RECORD: (METADATA_FILTER_REVIEWED, CHATKIT_TICKET_REVIEWED),
            CHATKIT_TICKET_RECORD: (CHATKIT_TICKET_REVIEWED, GRAPHICS_REVIEWED),
            GRAPHICS_RECORD: (GRAPHICS_REVIEWED, VECTOR_EXPIRATION_REVIEWED),
            VECTOR_EXPIRATION_RECORD: (VECTOR_EXPIRATION_REVIEWED, ENVIRONMENT_FILE_PAGE_REVIEWED),
            ENVIRONMENT_FILE_PAGE_RECORD: (ENVIRONMENT_FILE_PAGE_REVIEWED, VOICE_DELETION_REVIEWED),
            VOICE_DELETION_RECORD: (VOICE_DELETION_REVIEWED, VECTOR_INGESTION_REVIEWED),
            VECTOR_INGESTION_RECORD: (VECTOR_INGESTION_REVIEWED, STORE_VIEWS_REVIEWED),
            STORE_VIEWS_RECORD: (STORE_VIEWS_REVIEWED, COMPLETION_LIMIT_REVIEWED),
            COMPLETION_LIMIT_RECORD: (COMPLETION_LIMIT_REVIEWED, PROJECTION_REVIEWED),
            PROJECTION_RECORD: (PROJECTION_REVIEWED, PRODUCER_REVIEWED),
            PRODUCER_RECORD: (PRODUCER_REVIEWED, OVERLAP_DISCOVERY_REVIEWED),
            OVERLAP_DISCOVERY_RECORD: (OVERLAP_DISCOVERY_REVIEWED, STREAM_TEXT_REVIEWED),
            STREAM_TEXT_RECORD: (STREAM_TEXT_REVIEWED, WEB_PROVIDER_REVIEWED),
            WEB_PROVIDER_RECORD: (WEB_PROVIDER_REVIEWED, BATCH_CANCEL_REVIEWED),
            BATCH_CANCEL_RECORD: (BATCH_CANCEL_REVIEWED, DIAGNOSTIC_OUTPUT_REVIEWED),
            DIAGNOSTIC_OUTPUT_RECORD: (DIAGNOSTIC_OUTPUT_REVIEWED, UPLOAD_COMPLETION_REVIEWED),
            UPLOAD_COMPLETION_RECORD: (UPLOAD_COMPLETION_REVIEWED, PENDING_BROWSER_REVIEWED),
            PENDING_BROWSER_RECORD: (PENDING_BROWSER_REVIEWED, ASSET_RETRIEVAL_REVIEWED),
            ASSET_RETRIEVAL_RECORD: (ASSET_RETRIEVAL_REVIEWED, CURSOR_PAGE_REVIEWED),
            CURSOR_PAGE_RECORD: (CURSOR_PAGE_REVIEWED, AGENT_TURN_CACHE_REVIEWED),
            AGENT_TURN_CACHE_RECORD: (AGENT_TURN_CACHE_REVIEWED, RECORDING_DOWNLOAD_REVIEWED),
            RECORDING_DOWNLOAD_RECORD: (RECORDING_DOWNLOAD_REVIEWED, NODE_SDK_REVIEWED),
            NODE_SDK_RECORD: (NODE_SDK_REVIEWED, PROGRAM_SDK_REVIEWED),
            PROGRAM_SDK_RECORD: (PROGRAM_SDK_REVIEWED, COMPACT_MEDIA_REVIEWED),
            COMPACT_MEDIA_RECORD: (COMPACT_MEDIA_REVIEWED, MCP_ERROR_REVIEWED),
            COMPACT_WINDOW_RECORD: (COMPACT_WINDOW_REVIEWED, MCP_ERROR_REVIEWED),
            MCP_ERROR_RECORD: (MCP_ERROR_REVIEWED, CACHE_RETENTION_REVIEWED),
            CACHE_RETENTION_RECORD: (CACHE_RETENTION_REVIEWED, LAYER_REVIEWED),
            LAYER_RECORD: (LAYER_REVIEWED, INTERRUPTED_RETRY_REVIEWED),
            INTERRUPTED_RETRY_RECORD: (INTERRUPTED_RETRY_REVIEWED, GRID_REVIEWED),
            GRID_RECORD: (GRID_REVIEWED, FORK_REVIEWED),
            FORK_RECORD: (FORK_REVIEWED, CLIENT_SHELL_REVIEWED),
            CLIENT_SHELL_RECORD: (CLIENT_SHELL_REVIEWED, PATCH_REVIEWED),
            PATCH_RECORD: (PATCH_REVIEWED, LOCAL_SHELL_REVIEWED),
            LOCAL_SHELL_RECORD: (LOCAL_SHELL_REVIEWED, APPROVAL_IDS_REVIEWED),
            APPROVAL_IDS_RECORD: (APPROVAL_IDS_REVIEWED, COMPACT_REVIEWED),
            COMPACT_RECORD: (COMPACT_REVIEWED, PARTS_REVIEWED),
            PARTS_RECORD: (PARTS_REVIEWED, NULL_HISTORY_REVIEWED),
            NULL_HISTORY_RECORD: (NULL_HISTORY_REVIEWED, TOOL_MAP_REVIEWED),
            TOOL_MAP_RECORD: (TOOL_MAP_REVIEWED, REGION_REVIEWED),
            REGION_RECORD: (REGION_REVIEWED, VIDEO_CLIP_REVIEWED),
            VIDEO_CLIP_RECORD: (VIDEO_CLIP_REVIEWED, RESPONSE_FAILURE_REVIEWED),
            RESPONSE_FAILURE_RECORD: (RESPONSE_FAILURE_REVIEWED, EVAL_CANCEL_REVIEWED),
            EVAL_CANCEL_RECORD: (EVAL_CANCEL_REVIEWED, FRAME_REVIEWED),
            FRAME_RECORD: (FRAME_REVIEWED, VISUAL_ANSWER_REVIEWED),
            VISUAL_ANSWER_RECORD: (VISUAL_ANSWER_REVIEWED, MEDIA_HANDOFF_REVIEWED),
            MEDIA_HANDOFF_RECORD: (MEDIA_HANDOFF_REVIEWED, SESSION_CONTROL_REVIEWED),
            SESSION_CONTROL_RECORD: (SESSION_CONTROL_REVIEWED, CHATKIT_WIDGET_REVIEWED),
            CHATKIT_WIDGET_RECORD: (CHATKIT_WIDGET_REVIEWED, CHATKIT_IMAGE_REVIEWED),
            CHATKIT_IMAGE_RECORD: (CHATKIT_IMAGE_REVIEWED, CHATKIT_WORKFLOW_REVIEWED),
            CHATKIT_WORKFLOW_RECORD: (CHATKIT_WORKFLOW_REVIEWED, CHATKIT_GENERATION_REVIEWED),
            CHATKIT_GENERATION_RECORD: (CHATKIT_GENERATION_REVIEWED, CHATKIT_BROWSER_REVIEWED),
            CHATKIT_BROWSER_RECORD: (CHATKIT_BROWSER_REVIEWED, CHATKIT_ACTIONS_REVIEWED),
            CHATKIT_ACTIONS_RECORD: (CHATKIT_ACTIONS_REVIEWED, CHATKIT_RETRY_REVIEWED),
            CHATKIT_RETRY_RECORD: (CHATKIT_RETRY_REVIEWED, STORED_REFUSAL_REVIEWED),
            STORED_REFUSAL_RECORD: (STORED_REFUSAL_REVIEWED, TYPED_HISTORY_REVIEWED),
            TYPED_HISTORY_RECORD: (TYPED_HISTORY_REVIEWED, TRACK_REVIEWED),
            TRACK_RECORD: (TRACK_REVIEWED, CHARACTER_REVIEWED),
            CHARACTER_RECORD: (CHARACTER_REVIEWED, COMPOSER_REVIEWED),
            COMPOSER_RECORD: (COMPOSER_REVIEWED, PAGINATION_REVIEWED),
            PAGINATION_RECORD: (PAGINATION_REVIEWED, UPLOAD_REVIEWED),
            UPLOAD_RECORD: (UPLOAD_REVIEWED, FEEDBACK_REVIEWED),
            FEEDBACK_RECORD: (FEEDBACK_REVIEWED, METEOR_REVIEWED),
            METEOR_RECORD: (METEOR_REVIEWED, HISTORY_REVIEWED),
            HISTORY_RECORD: (HISTORY_REVIEWED, SAFETY_REVIEWED),
            SAFETY_RECORD: (SAFETY_REVIEWED, COSINE_REVIEWED),
            COSINE_RECORD: (COSINE_REVIEWED, EVAL_REVIEWED),
            EVAL_RECORD: (EVAL_REVIEWED, CHATKIT_REVIEWED),
            CHATKIT_RECORD: (CHATKIT_REVIEWED, PREPARATION_REVIEWED),
            PREPARATION_RECORD: (PREPARATION_REVIEWED, HOSTED_LIFECYCLE_REVIEWED),
            HOSTED_LIFECYCLE_RECORD: (HOSTED_LIFECYCLE_REVIEWED, WEBHOOK_REVIEWED),
            WEBHOOK_RECORD: (WEBHOOK_REVIEWED, AUTOMATION_REVIEWED),
            AUTOMATION_RECORD: (AUTOMATION_REVIEWED, TRANSLATOR_REVIEWED),
        }[value['format']]
        digest = record_hash(value)
        allowed = {current.get(value['profile'])}
        if value['format'] == SESSION_CONTROL_RECORD:
            allowed.update(pins.get(value['profile']) for pins in
                           (SESSION_CONTROL_PILOT_REVIEWED, SESSION_CONTROL_RECOVERY_REVIEWED))
        ledger.require(digest in allowed, 'profile differs from the qualified delivery handoff')
        prior = previous_record(value)
        prior_digest = record_hash(prior)
        ledger.require(prior_digest == previous.get(value['profile']),
                       'delivery handoff lost its issued predecessor')
        # The stored envelope has already reconstructed this exact predecessor.
        # Compare the entire permitted migration before validating its ancestry.
        reproduced = _reuse_envelope(value, prior, prior_digest)
        ledger.require(ledger.canonical(reproduced) == ledger.canonical(value['reused_business']),
                       'delivery handoff predecessor differs')
        # Two distinct payloads can descend from the same issued record.
        # The current edge and the complete reconstructed parent were checked above.
        if (on_verified_predecessor is None or
                not profile_evidence.live_record_verified(prior_digest)):
            validate(prior, on_verified_predecessor=on_verified_predecessor)
        if on_verified_predecessor is not None:
            on_verified_predecessor(prior_digest)
        return value['reused_business']
    if value['format'] == TRANSLATOR_RECORD:
        name = value['profile']
        ledger.require(record_hash(value) == TRANSLATOR_REVIEWED.get(name),
                       'translation record differs from its qualification')
        prior = previous_record(value)
        ledger.require(record_hash(prior) == CODE_REVIEWED.get(name),
                       'translation transport lost its issued predecessor')
        validate(prior)
        return value['reused_business']
    if value['format'] == CODE_RECORD:
        name = value['profile']
        ledger.require(record_hash(value) == CODE_REVIEWED.get(name),
                       'interpreter record differs from its qualification')
        prior = previous_record(value)
        ledger.require(record_hash(prior) == SKILLS_REVIEWED.get(name),
                       'interpreter qualification lost its released predecessor')
        validate(prior)
        return value['reused_business']
    if value['format'] == SKILLS_RECORD:
        name = value['profile']
        ledger.require(record_hash(value) == SKILLS_REVIEWED.get(name),
                       'skill workspace profile differs from its qualification')
        prior = previous_record(value)
        ledger.require(record_hash(prior) == ASSISTANTS_REVIEWED.get(name),
                       'skill workspace qualification lost its released predecessor')
        validate(prior)
        return value['reused_business']
    if value['format'] == ASSISTANTS_RECORD:
        name = value['profile']
        ledger.require(record_hash(value) == ASSISTANTS_REVIEWED.get(name),
                       'Assistants qualification differs from the reviewed capacity')
        prior = previous_record(value)
        ledger.require(record_hash(prior) == TRANSLATION_REVIEWED.get(name),
                       'Assistants qualification lost its released predecessor')
        validate(prior)
        return value['reused_business']
    if value['format'] == TRANSLATION_RECORD:
        name = value['profile']
        ledger.require(record_hash(value) == TRANSLATION_REVIEWED.get(name),
                       'translation qualification differs from the reviewed run')
        prior = previous_record(value)
        ledger.require(record_hash(prior) in SUBAGENT_REVIEWED.get(name, ()),
                       'translation qualification lost the reviewed predecessor')
        validate(prior)
        return value['reused_business']
    if value['format'] == SUBAGENT_RECORD:
        name = value['profile']
        ledger.require(record_hash(value) in SUBAGENT_REVIEWED.get(name, ()),
                       'subagent qualification differs from the reviewed capacity handoff')
        prior = previous_record(value)
        ledger.require(record_hash(prior) == MANAGED_TOOL_REVIEWED.get(name),
                       'subagent qualification lost the managed tool predecessor')
        validate(prior)
        return value['reused_business']
    if value['format'] == MANAGED_TOOL_RECORD:
        name = value['profile']
        ledger.require(record_hash(value) == MANAGED_TOOL_REVIEWED.get(name),
                       'managed tools differ from the reviewed capacity handoff')
        prior = previous_record(value)
        ledger.require(record_hash(prior) == ARTIFACT_REVIEWED.get(name),
                       'managed tool qualification lost the artifact predecessor')
        validate(prior)
        return value['reused_business']
    if value['format'] == ARTIFACT_RECORD:
        name = value['profile']
        ledger.require(record_hash(value) == ARTIFACT_REVIEWED.get(name),
                       'artifact qualification differs from reviewed primary/light evidence')
        prior = previous_record(value)
        ledger.require(record_hash(prior) in WORKSPACE_REVIEWED.get(name, ()),
                       'artifact qualification lost the hosted workspace predecessor')
        validate(prior)
        return value['reused_business']
    if value['format'] == WORKSPACE_RECORD:
        name = value['profile']
        ledger.require(record_hash(value) in WORKSPACE_REVIEWED.get(name, ()),
                       'workspace differs from the reviewed handoff')
        prior = previous_record(value)
        ledger.require(record_hash(prior) == ENVIRONMENT_REVIEWED.get(name),
                       'workspace lost the reviewed template predecessor')
        validate(prior)
        return value['reused_business']
    if value['format'] == ENVIRONMENT_RECORD:
        name = value['profile']
        ledger.require(record_hash(value) == ENVIRONMENT_REVIEWED.get(name),
                       'template and session trace qualification differs from the reviewed handoff')
        prior = previous_record(value)
        ledger.require(record_hash(prior) == OAUTH_REVIEWED.get(name),
                       'template qualification lost the OAuth predecessor')
        validate(prior)
        return value['reused_business']
    if value['format'] == OAUTH_RECORD:
        name = value['profile']
        ledger.require(record_hash(value) == OAUTH_REVIEWED.get(name),
                       'OAuth qualification differs from the reviewed credential exchange')
        prior = previous_record(value)
        ledger.require(record_hash(prior) == VAULT_REVIEWED.get(name),
                       'OAuth qualification lost the Vault predecessor')
        validate(prior)
        return value['reused_business']
    if value['format'] == VAULT_RECORD:
        name = value['profile']
        ledger.require(record_hash(value) == VAULT_REVIEWED.get(name),
                       'Vault handoff differs from the reviewed run')
        prior = previous_record(value)
        ledger.require(record_hash(prior) == SESSION_REVIEWED.get(name),
                       'Vault qualification lost the session predecessor')
        validate(prior)
        return value['reused_business']
    if value['format'] == SESSION_RECORD:
        name = value['profile']
        ledger.require(record_hash(value) == SESSION_REVIEWED.get(name),
                       'session handoff differs from the reviewed qualification')
        prior = previous_record(value)
        ledger.require(record_hash(prior) == REGISTRATION_REVIEWED.get(name),
                       'session handoff lost the registered predecessor')
        validate(prior)
        return value['reused_business']
    if value['format'] == REGISTRATION_RECORD:
        name = value['profile']
        ledger.require(record_hash(value) == REGISTRATION_REVIEWED.get(name),
                       'Agent registration differs from its reviewed qualification')
        prior = previous_record(value)
        ledger.require(record_hash(prior) == REFRESH_REVIEWED.get(name),
                       'Agent registration lost the qualified interruption recovery')
        validate(prior)
        return value['reused_business']
    if value['format'] == AGENT_RECORD_FORMAT:
        name = value['profile']
        if value['reused_business'].get('format') == AGENT_REFRESH:
            ledger.require(record_hash(value) == REFRESH_REVIEWED.get(name),
                           'agent recovery differs from the reviewed profile')
            prior = previous_record(value)
            ledger.require(record_hash(prior) == AGENT_REVIEWED.get(name),
                           'agent recovery lost the registered hosted business')
            validate(prior)
            return value['reused_business']
        ledger.require(record_hash(value) == AGENT_REVIEWED.get(name),
                       'hosted agent qualification differs from the reviewed run')
        prior = previous_record(value)
        ledger.require(prior['format'] == BETA_RECORD_FORMAT and
                       record_hash(prior) == BETA_REVIEWED[name],
                       'hosted agent qualification lost the registered Beta source')
        validate(prior)
        return value['reused_business']
    if value['format'] == BETA_RECORD_FORMAT:
        name = value['profile']
        ledger.require(record_hash(value) == BETA_REVIEWED.get(name),
                       'Beta qualification differs from reviewed business and run identities')
        prior = previous_record(value)
        ledger.require(prior['format'] == RECORD_FORMAT and
                       record_hash(prior) == REVIEWED[name]['selected'],
                       'Beta qualification lost its accepted Live source')
        validate(prior)
        return value['reused_business']
    expected = REVIEWED.get(value['profile'])
    ledger.require(expected and value['format'] == RECORD_FORMAT and
                   record_hash(value) == expected['selected'],
                   'Live qualification differs from reviewed business and run identities')
    previous = previous_record(value)
    ledger.require(record_hash(previous) == expected['previous'],
                   'Live qualification lost historical business or its original failures')
    profile_trace_reuse.validate(previous)
    return value['reused_business']
