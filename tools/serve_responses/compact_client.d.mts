import type {CompactWindow} from './stream_client.mjs';

/** Submit once. A lost reply leaves the outcome unknown. */
export declare function compactWindow<T extends object>(
  client: {withOptions(...args: never[]): unknown},
  request: T extends readonly unknown[] ? never : T,
  options?: {beta?: boolean; multiAgent?: boolean; signal?: AbortSignal},
): Promise<CompactWindow>;
