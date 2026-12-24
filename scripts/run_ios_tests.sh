#!/bin/zsh
# Runs the app's unit tests on a simulator and always keeps what happened, pass or fail:
#   ios/test-results/<date-time>/log.txt          the whole xcodebuild output
#   ios/test-results/<date-time>/result.xcresult  the result bundle (open it in Xcode)
#   ios/test-results/<date-time>/failures.txt     each failed test by name, with its message
# ios/test-results/latest points at the newest run.
#
#   scripts/run_ios_tests.sh                                      every SandyAppTests test
#   scripts/run_ios_tests.sh -only-testing:SandyAppTests/OutboxTests   just some
#   scripts/run_ios_tests.sh --boot                               only starts the simulator
# SANDY_SIM picks the simulator (default: iPhone 16 Pro).
set -u
root=${0:A:h:h}

# A cold simulator takes minutes to start, so CI starts it first and builds meanwhile; both ask
# here for the same one, the newest iOS, which is what xcodebuild picks by a bare name.
simulator_id() {
  xcrun simctl list devices available --json | python3 -c '
import json, re, sys
found = [([int(n) for n in re.findall(r"\d+", runtime.rsplit(".", 1)[-1])], device["udid"])
         for runtime, devices in json.load(sys.stdin)["devices"].items() if ".iOS-" in runtime
         for device in devices if device["name"] == sys.argv[1]]
print(max(found)[1] if found else "")' "${SANDY_SIM:-iPhone 16 Pro}"
}
if [[ ${1:-} == --boot ]]; then
  xcrun simctl boot "$(simulator_id)"
  exit
fi

results=$root/ios/test-results
out=$results/$(date +%Y-%m-%d_%H-%M-%S)
mkdir -p $out

(( $# )) || set -- -only-testing:SandyAppTests
app=(-project $root/ios/SandyApp.xcodeproj -scheme SandyApp
     -destination "platform=iOS Simulator,name=${SANDY_SIM:-iPhone 16 Pro}")
# CI throws the build away: no index for an editor. A laptop keeps it, Xcode shares the build.
if [[ -n ${CI:-} ]]; then
  sim=$(simulator_id)
  app=(-project $root/ios/SandyApp.xcodeproj -scheme SandyApp
       -destination "platform=iOS Simulator,id=$sim" COMPILER_INDEX_STORE_ENABLE=NO)
fi
xcodebuild build-for-testing $app "$@" > $out/log.txt 2>&1
code=$?
built=$SECONDS
if (( code == 0 )); then
  # Started already or not, the tests wait for it to be ready.
  [[ -n ${CI:-} ]] && xcrun simctl bootstatus $sim -b >> $out/log.txt 2>&1
  booted=$SECONDS
  xcodebuild test-without-building $app -resultBundlePath $out/result.xcresult "$@" >> $out/log.txt 2>&1
  code=$?
fi
echo "took: build ${built} s, simulator $(( ${booted:-SECONDS} - built )) s more, tests $(( SECONDS - ${booted:-SECONDS} )) s"
ln -sfn $out $results/latest

# Failures by name from the result bundle: it also names a failure outside a test case's own
# lines (a suite's set-up, a crash), which the log alone may not.
if [[ -d $out/result.xcresult ]]; then
  xcrun xcresulttool get test-results summary --path $out/result.xcresult > $out/summary.json 2>/dev/null
  python3 - $out/summary.json > $out/failures.txt <<'EOF'
import json, sys
try:
    summary = json.load(open(sys.argv[1]))
except (OSError, ValueError):
    sys.exit()
print(f"result: {summary.get('result')}  passed: {summary.get('passedTests')}  "
      f"failed: {summary.get('failedTests')}  expected failures: {summary.get('expectedFailures')}")
for f in summary.get("testFailures", []):
    print(f"FAILED {f.get('testIdentifierString') or f.get('testName')}: {f.get('failureText', '').strip()}")
EOF
fi
grep -E "Test Case .* failed|error: -\[|BUILD FAILED|\.swift:[0-9]+:[0-9]+: error" $out/log.txt >> $out/failures.txt

grep -E "TEST (EXECUTE )?(SUCCEEDED|FAILED)|BUILD FAILED" $out/log.txt | tail -1
cat $out/failures.txt
echo "kept in $out"
exit $code
