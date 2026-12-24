# Final ZIP codec migration on Thor

[Issue #1535](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1535)
continues the [shared ZIP reader and skill writer](../native-zip-20261224/README.md).
The native worker now handles ZIP method 98, randomized BZip2 blocks and
XZ filters directly. The build, worker protocol and executable have no
libarchive path. The existing document and skill sandboxes, cancellation,
size checks and original upload storage remain in place. Office XML and HTML
parsing still have their own libxml2 dependency at this revision.

## Implementation and test references

* The bit flip positions for the obsolete BZip2 variant were measured with
  a known block and a toggled randomization flag. A comparison before the
  checksum produced 1,234 bit differences. The 512 gaps repeat every
  278,212 bytes. Test inputs were preconditioned and checksums recomputed
  independently. They are synthetic, including a block spanning two periods.
* [XZ filter chains](https://tukaani.org/xz/xz-file-format.txt) unwind
  per block in reverse order. The test encoder used XZ Utils 5.4.5.
  Delta and the seven branch converters available on this device were tested
  with offsets, short tails, mixed chains and multiple blocks.
* PPMd variant I follows Dmitry Shkarin's model and Dmitry Subbotin's range
  coding. Algorithm references included the public domain implementations
  by Igor Pavlov in the [LZMA SDK](https://www.7-zip.org/sdk.html) and
  [7-Zip 24.09](https://github.com/ip7z/7zip/tree/24.09/C).
  The project uses its own C++ interval, arena and predictor. Release builds
  do not compile, link or run these references. Both nonzero recovery
  selectors use cut-off as observed with the existing libarchive 3.7.2
  reader. No new freeze-mode compatibility is claimed.

## L2 evidence

[Build and host](checks.json) records the three direct link checks, the
production command scan, absence of legacy entry points in the programs
and 65 focused tests. A PPMd Office file now uses one worker, with the
same extracted text. A separate AddressSanitizer and UndefinedBehaviorSanitizer
run reached its 180 second limit. All eight disjoint batches then finished
without diagnostics on 268 complete and 2,149 truncated PPMd members.

[Comparisons](comparison.json) include 930 reads and 130 byte-identical
writes against the preceding main revision. The new sandboxed reader's
process maps lacked libarchive. Direct tests cover 16 randomized BZip2
blocks and 304 XZ members with four negative checks each. Of 268 PPMd
members, 235 used PyPPMd 1.3.3 across orders 2 through 16, three came from
7-Zip and 30 used a 1 MiB arena on longer data under three recovery flags.
The last set includes cut-off streams labelled with selector 2 to verify
the old reader's behavior. Each member was checked against its original
bytes and the old reader. Five additional tests per member cover short
input, trailing bytes, incorrect length and two cancellation points. These
finite checks do not cover every possible compressed stream.

[One Thor lease](lease.json) and [HTTP results](business.json) record
a directory upload, byte-exact reimport, invalid PPMd rejection with
unchanged record and bytes, and a 19-entry version using all seven methods.
The last ten entries add randomized BZip2, all eight XZ filters and PPMd.
A separate historical PPMd skill was downloaded and removed. Both deletions,
404, Chat 42, durable stop, resource settlement and lease release were checked.
The registered service, engine and publication snapshots matched their
pre-test values, with rev796 stable, stopped and automatic start disabled.

Run <code>python3 -IB docs/evidence/native-codecs-20261224/verify.py</code>
to verify the saved records. Revert this change as a unit to restore the
prior worker protocol and codec path. No stored object or installed package
was migrated. The remaining [production dependencies](../../ARCHITECTURE.md#生产依赖边界)
and deployment qualification stay open under #1491.
