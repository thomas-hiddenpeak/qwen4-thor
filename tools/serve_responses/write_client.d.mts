/** Disposable SDK copy for one direct API write. A lost reply requires reconciliation. */
export declare function singleWriteClient<T extends {withOptions(...args: never[]): unknown}>(
  client: T,
): Omit<T, 'withOptions'>;
