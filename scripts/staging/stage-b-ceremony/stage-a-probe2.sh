set -u
P=/host/var/lib/voice-nats-preservation
M=$P/installed/code/capture-manifest.json
echo '===CURRENT-MANIFEST-STATS==='
ls -la $M 2>&1
echo "member_countApprox: $(grep -o '\"[^\"]*\": \"[a-f0-9]\{64\}\"' $M 2>/dev/null | wc -l)"
echo "resource_claim_present: $(grep -c 'resource_claim.py' $M 2>/dev/null)"
echo "source_authority_present: $(grep -c 'source_authority.py' $M 2>/dev/null)"
echo '===ROLLOUT-0e2-FULL==='
ls -la $P/rollout-0e2be62a3326/ 2>&1
echo '===INSTALLED-JOURNAL==='
ls -la $P/installed/journal/ 2>&1 | head -20
echo '===ACTIVE-RELEASE==='
cat $P/installed/active-release.json 2>&1
echo
echo '===ROLLOUT-CODE-DIRS==='
ls -d $P/rollout-* 2>/dev/null | head -20
echo '===DONE==='
