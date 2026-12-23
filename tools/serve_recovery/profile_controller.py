"""Qualified profile coordination; caller alone drains and asks Guardian."""
import copy
import os

from tools.serve_recovery import ledger, policy, profile_contract, profile_memory
from tools.serve_recovery import profile_policy, profile_runtime
from tools.serve_recovery import resource_client as resource_memory
from tools.serve_service import supervisor


class Profiles:
    def __init__(self, controller, registry, binding):
        base = controller.base
        expected = profile_contract.binding(base['files']['q4t'],
            base['protocol_sha256'], base['model_files'],
            controller.manifest['model_assets'], base['settings'].get('native_embedding'),
            base['settings'].get('native_asr'), base['settings'].get('native_tts'),
            base['settings'].get('native_tts_base'), base['settings'].get('native_tts_design'))
        profile_contract.validate(registry)
        ledger.require(registry['identity'] == expected and
            registry['profiles']['primary'] == base['settings']['profile'],
            'controller qualified capacity differs')
        self.original = copy.deepcopy(base)
        self.registry = registry
        boot = supervisor.process_identity(os.getpid())['boot_id']
        self.selection = profile_runtime.Selection(binding, registry, boot,
            configuration=controller.manifest['recovery_profile_policy'])
        self.detector = None
        self.resource_pressure = resource_memory.ReclaimPressure()
        self.launch = None
        self.memory_fault = False
        self.generation = 0

    def step(self, *, allow_start=True):
        self.selection.step(allow_start=allow_start)

    def prepare_launch(self, controller, observation):
        runtime = self.selection
        floors = getattr(controller, 'startup_memory_floors', None)
        if self.launch is None:
            runtime.unpark()
            if not runtime.ready():
                controller.reason = runtime.error or 'profile_state_wait'
                return False
            state = runtime.state
            generation = max(self.generation, state['completed_generation'])
            if self.memory_fault and state['selected'] == 'primary' and state['pending'] is None:
                runtime.prepare('light', 'confirmed_memory_fault', generation)
                controller.reason = 'profile_memory_fault_switch_wait'
                return False
            result = profile_memory.cold(self.registry, state, observation,
                                         floors=floors, memory_fault=self.memory_fault)
            if not result['ready']:
                if result['target'] is not None:
                    runtime.prepare(result['target'], result['reason'], generation)
                controller.reason = result['reason']
                return False
            self.launch = result['target']
            controller.base = copy.deepcopy(self.original)
            controller.settings = controller.base['settings']
            controller.settings['profile'] = copy.deepcopy(self.registry['profiles'][self.launch])
        # No helper, even our own storage process, can bypass the Guardian's
        # proof that the previous complete model/auxiliary tree is empty.
        if not runtime.park():
            controller.reason = 'profile_worker_reap'
            return False
        # A valid selection is not a RAM reservation; recheck before every
        # grant, including after an asynchronous helper reap.
        try:
            free = profile_memory.available(observation)
        except (ValueError, KeyError, TypeError):
            controller.reason = 'memory_unknown'
            return False
        # A second preflight can lose headroom while the worker is parked.
        # Drop the choice, reload the receipt and reselect before any grant.
        promoting = (runtime.state['pending'] is not None and
                     runtime.state['pending']['target'] == 'primary')
        if free < profile_memory.required(self.registry, self.launch, observation,
                                          floors if promoting else None):
            controller.reason = 'memory_headroom'
            self.launch = None
            return False
        return True

    def started(self, generation):
        self.generation = generation
        self.memory_fault = False
        self.detector = None
        self.resource_pressure.reset()
        self.selection.unpark()

    def startup_pressure(self, generation):
        self.generation = generation
        self.memory_fault = True

    def fault(self, controller, kind):
        if (kind == policy.FaultKind.RESOURCE_EXHAUSTED and controller.watchdog is not None and
                controller.watchdog.snapshot().get('reason') == 'critical_memory_pressure'):
            self.memory_fault = True

    def switch_ready(self, controller):
        """True only AFTER a qualified intent is durably confirmed."""
        runtime = self.selection
        try:
            ready = runtime.ready()
            if not ready:
                if controller.phase == 'READY':
                    controller.reason = runtime.error or 'profile_state_wait'
                # Keep observing during an ordinary write. A lost helper or
                # uncertain journal breaks continuity even if it comes back.
                if not (self.launch == 'light' and runtime.operation == 'prepare'
                        and runtime.error == 'profile_commit_wait'):
                    self.detector = None
                    self.resource_pressure.reset()
                    return False
            state = runtime.state
            pending = state['pending']
            if pending is not None:
                if not ready:
                    return False
                if pending['target'] == self.launch:
                    runtime.confirm(controller.grant['generation'], self.launch)
                    return False
                ledger.require(pending['source'] == self.launch and
                    pending['source_generation'] <= controller.grant['generation'],
                    'pending profile belongs to another model generation')
                if pending['target'] == 'light':
                    return True
            ledger.require(state['selected'] == self.launch,
                           'active model differs from durable profile')
            if self.detector is None:
                self.detector = profile_memory.Detector(self.registry, state['configuration'])
                self.promotion_barrier = None
            now = runtime.nanos()
            resources = getattr(controller, 'resource_memory', None)
            observed = None if resources is None else resources.snapshot()
            if self.launch == 'light' and observed is not None:
                # The collector itself occupies a task slot. Saturation can
                # precede the first denied fork. Rebuild both recovery clocks
                # before retiring light, even with an intent already on disk.
                try:
                    policy_record = resources.binding['publication']['record']['policy']
                    limit = policy_record['service']['pids_max']
                    tasks = observed['memcg']['pids.current']
                except (AttributeError, KeyError, TypeError):
                    observed = None
                else:
                    if not (ledger.integer(limit, minimum=1) and
                            ledger.integer(tasks, minimum=1) and tasks < limit):
                        observed = None
            q = self.registry['qualifications']
            extra = q['primary']['startup_required_bytes']-q['light']['startup_required_bytes']
            pressure = self.resource_pressure.observe(
                observed if controller.phase == 'READY' else None, now,
                state['configuration']['pressure_seconds'], extra)
            recover = resources is None or self.resource_pressure.clear
            result = self.detector.assess(self.launch, controller.watchdog.snapshot(), now,
                ready=controller.phase == 'READY' and (self.launch != 'light' or recover))
            if self.launch == 'primary' and pressure:
                result = dict(target='light', reason='sustained_memory_pressure')
            if (result is not None and self.launch == 'light' and resources is not None
                    and not self.resource_pressure.recovered(state['configuration']['recovery_seconds'])):
                result = None
            if not ready:
                return False
            if controller.phase == 'READY' and self.launch == 'light':
                controller.reason = 'serving_light'
            if pending is not None:
                # A durable intent spends budget without reserving RAM.
                # Both observations must postdate our first read of this
                # receipt. Keep serving light on the same intent while waiting.
                if (self.promotion_barrier is None or
                        self.promotion_barrier[0] != pending['request_id']):
                    self.promotion_barrier = (pending['request_id'], now)
                after = self.promotion_barrier[1]
                if controller.grant['generation'] > pending['source_generation']:
                    # A new light generation did not earn residency in the
                    # previous process. Keep the original charged intention.
                    config = state['configuration']
                    hold = max(config['minimum_light_seconds'], config['cooldown_seconds'])
                    if now - after < hold * ledger.SECOND:
                        return False
                return (result is not None and result['target'] == 'primary'
                        and self.detector.last > after
                        and (resources is None or self.resource_pressure.last > after))
            if result is not None:
                runtime.prepare(result['target'], result['reason'], controller.grant['generation'])
        except Exception:
            runtime.error = 'profile_state_unavailable'
            if self.detector is not None: self.detector.reset()
            self.resource_pressure.reset()
        return False

    def retired(self):
        self.launch = None
        self.detector = None
        self.resource_pressure.reset()
        self.selection.park()

    def close(self):
        return self.selection.close()
