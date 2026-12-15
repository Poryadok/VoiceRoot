set -u
P=/host/var/lib/voice-nats-preservation
echo '===INSTALLED==='
ls -la $P/installed/ 2>&1 | head -35
echo '===INSTALLED-CODE==='
ls $P/installed/code/ 2>&1 | head -12
echo '===CAPTURE-MANIFEST-HEAD==='
head -c 400 $P/installed/code/capture-manifest.json 2>&1
echo
echo '===ROLLOUT-0e2==='
ls -la $P/rollout-0e2be62a3326/ 2>&1 | head -25
echo '===INBOX==='
find $P -maxdepth 3 -name '*inbox*' -exec ls -ld {} \; 2>/dev/null | head -10
echo '===LOCK==='
find $P -maxdepth 3 -name '*lock*' -exec ls -ld {} \; 2>/dev/null | head -10
echo '===JOURNAL==='
find $P -maxdepth 3 -name '*journal*' 2>/dev/null | head -10
echo '===DONE==='
