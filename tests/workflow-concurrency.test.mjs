import assert from "node:assert/strict";
import { readdir, readFile } from "node:fs/promises";
import test from "node:test";

const workflowsDirectory = new URL("../.github/workflows/", import.meta.url);

test("pull request workflows cancel superseded runs without duplicating branch CI", async () => {
  const files = (await readdir(workflowsDirectory)).filter((file) => file.endsWith(".yml") || file.endsWith(".yaml"));
  const pullRequestWorkflows = [];

  for (const file of files) {
    const source = await readFile(new URL(file, workflowsDirectory), "utf8");
    if (!/^  pull_request:\s*$/m.test(source)) {
      continue;
    }

    pullRequestWorkflows.push(file);
    assert.match(source, /^concurrency:\s*$/m, `${file} must define workflow concurrency`);
    assert.match(source, /^  cancel-in-progress: true\s*$/m, `${file} must cancel superseded runs`);
    assert.match(source, /github\.event\.pull_request\.head\.repo\.full_name \|\| github\.repository/, `${file} must isolate head repositories`);
    assert.match(source, /github\.event\.pull_request\.number \|\| github\.ref_name/, `${file} must group updates to the same pull request`);
    assert.match(source, /github\.event_name == 'schedule' && github\.run_id/, `${file} must keep scheduled runs independent`);
    assert.match(source, /github\.event_name == 'workflow_dispatch' && 'manual'/, `${file} must isolate manual runs`);

    if (/^  push:\s*$/m.test(source)) {
      const pushEvent = source.match(/^  push:\n((?:    .*\n)*)/m)?.[1] ?? "";
      assert.ok(
        /^    branches:\s*\[\s*main\s*\]$/m.test(pushEvent) || /^    branches:\n      - main$/m.test(pushEvent),
        `${file} must run push CI only on main`
      );
    }
  }

  assert.ok(pullRequestWorkflows.length > 0, "expected pull request workflows to validate");
});
