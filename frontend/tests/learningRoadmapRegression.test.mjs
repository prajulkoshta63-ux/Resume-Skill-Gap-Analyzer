/**
 * Phase 2.1 Learning Roadmap Regression & Quality Validation Suite
 * Run with: node tests/learningRoadmapRegression.test.mjs
 */

import assert from "node:assert/strict";
import { learningRoadmapCatalog, roadmapsList } from "../src/learningRoadmapCatalog.js";
import {
  findRoadmapBySkill,
  checkPrerequisites,
  getPersonalizedLearningSequence,
  normalizeSkillIdentifier,
  isRoadmapAvailable,
  buildFallbackLearningGuidance,
} from "../src/utils/learningRoadmapUtils.js";

let passed = 0;
function runTest(name, fn) {
  try {
    fn();
    passed++;
    console.log(`[PASS] ${name}`);
  } catch (err) {
    console.error(`[FAIL] ${name}`);
    console.error(err);
    process.exitCode = 1;
  }
}

console.log("=== Learning Roadmap Phase 2.1 Regression Tests ===\n");

// 1. All 59 roadmap catalog validations
runTest("Catalog contains exactly 59 unique skills with valid schema & 3 stages", () => {
  assert.equal(roadmapsList.length, 59);
  const ids = new Set(roadmapsList.map((r) => r.skillId));
  assert.equal(ids.size, 59);

  const requiredFields = [
    "skillId",
    "skillName",
    "aliases",
    "category",
    "description",
    "personalizedSuggestion",
    "prerequisites",
    "learningStages",
    "documentationResources",
    "youtubeResources",
    "freePracticeResources",
    "projects",
    "resumeGuidance",
    "knowledgeCheck",
  ];
  const urlRegex = /^https?:\/\/[^\s$.?#].[^\s]*$/i;

  for (const rm of roadmapsList) {
    for (const field of requiredFields) {
      assert.ok(rm[field] !== undefined && rm[field] !== null && rm[field] !== "", `${rm.skillId} missing ${field}`);
    }
    assert.equal(rm.learningStages.length, 3, `${rm.skillId} must have 3 stages`);
    for (const st of rm.learningStages) {
      assert.ok([1, 2, 3].includes(st.stageNumber));
      assert.ok(st.stageName.trim().length > 0);
      assert.ok(st.learningObjectives.length >= 2);
      assert.ok(st.orderedTopics.length >= 2);
      assert.ok(st.practicalExercises.length >= 2);
      assert.ok(st.completionCriteria.trim().length > 0);
    }
    for (const r of [...rm.documentationResources, ...rm.youtubeResources, ...rm.freePracticeResources]) {
      assert.match(r.url, urlRegex, `Invalid URL in ${rm.skillId}: ${r.url}`);
    }
  }
});

// 2. Node.js resource URL fix
runTest("Node.js documentation resource uses verified https://nodejs.org/en/learn", () => {
  const nodejs = learningRoadmapCatalog["node-js"];
  assert.ok(nodejs);
  const urls = nodejs.documentationResources.map((d) => d.url);
  assert.ok(urls.includes("https://nodejs.org/en/learn"), "Expected https://nodejs.org/en/learn");
  assert.ok(!urls.includes("https://nodejs.org/en/docs/guides/"), "Dead URL must be removed");
});

// 3. HTML WCAG resource URL fix
runTest("HTML accessibility resource uses verified MDN Understanding WCAG URL", () => {
  const html = learningRoadmapCatalog["html"];
  assert.ok(html);
  const doc = html.documentationResources.find((d) =>
    d.url === "https://developer.mozilla.org/en-US/docs/Web/Accessibility/Understanding_WCAG",
  );
  assert.ok(doc, "Expected MDN Understanding WCAG URL");
  assert.match(doc.whatToStudy, /Perceivable, Operable, Understandable, and Robust/i);
  assert.ok(
    !html.documentationResources.some((d) => d.url.includes("w3.org/WAI/standards-guidelines/wcag")),
    "Old W3C URL must be replaced",
  );
});

// 4. Linux documentation resource URL fix
runTest("Linux documentation resource replaces Linux Journey with Debian GNU/Linux Reference", () => {
  const linux = learningRoadmapCatalog["linux"];
  assert.ok(linux);
  const urls = linux.documentationResources.map((d) => d.url);
  assert.ok(!urls.includes("https://linuxjourney.com/"), "Blocked linuxjourney.com URL must be replaced");
  const debianDoc = linux.documentationResources.find(
    (d) => d.url === "https://www.debian.org/doc/manuals/debian-reference/index.en.html",
  );
  assert.ok(debianDoc, "Expected Debian GNU/Linux Reference manual URL");
  assert.match(debianDoc.whatToStudy, /command line/i);
  assert.match(debianDoc.whatToStudy, /systemd/i);
  // Ensure ubuntu.com/server/docs is not duplicated
  assert.equal(urls.filter((u) => u === "https://ubuntu.com/server/docs").length, 1);
});

// 5. TypeScript roadmap content improvements
runTest("TypeScript Stage 3 and resume guidance reflect recommended defaults and honest claims", () => {
  const ts = learningRoadmapCatalog["typescript"];
  assert.ok(ts);
  const stage3 = ts.learningStages.find((s) => s.stageNumber === 3);
  assert.ok(stage3);
  const reactTopic = stage3.orderedTopics.find((t) => t.includes("Typing React"));
  assert.ok(reactTopic, "Stage 3 must include Typing React topic");
  assert.match(reactTopic, /standard function component props typing/i);
  assert.match(reactTopic, /React\.FC is optional/i);

  const bullet = ts.projects[0].resumeBulletExample;
  assert.ok(bullet);
  assert.ok(!/accelerating team velocity/i.test(bullet), "Must not claim accelerating team velocity");
  assert.ok(!/100%\s*type safety/i.test(bullet), "Must not claim 100% type safety");
  assert.ok(!/eliminating runtime payload errors/i.test(bullet), "Must not claim eliminating all runtime errors");
  assert.match(bullet, /Zod runtime validation/i);
  assert.match(bullet, /customize/i);
});

// 6. Roadmap utilities & JavaScript prerequisite cases
runTest("Roadmap utilities resolve aliases and evaluate JavaScript prerequisites accurately", () => {
  assert.equal(normalizeSkillIdentifier("ts"), "typescript");
  assert.equal(normalizeSkillIdentifier("JS"), "javascript");
  assert.equal(findRoadmapBySkill("typed javascript")?.skillId, "typescript");
  assert.equal(findRoadmapBySkill("UnknownSkillXYZ"), null);
  assert.equal(isRoadmapAvailable("UnknownSkillXYZ"), false);

  const tsRoadmap = findRoadmapBySkill("TypeScript");
  const satisfied = getPersonalizedLearningSequence(tsRoadmap, ["JavaScript", "HTML"]);
  assert.equal(satisfied.isAccelerated, true);
  assert.equal(satisfied.prerequisiteEvaluation.allSatisfied, true);
  assert.equal(satisfied.prerequisiteEvaluation.satisfiedPrerequisites[0].skillId, "javascript");

  const unsatisfied = getPersonalizedLearningSequence(tsRoadmap, ["Python", "SQL"]);
  assert.equal(unsatisfied.isAccelerated, false);
  assert.equal(unsatisfied.prerequisiteEvaluation.allSatisfied, false);
  assert.equal(unsatisfied.prerequisiteEvaluation.unsatisfiedPrerequisites[0].skillId, "javascript");
});

// 7. Phase 2.2: Zero alias collisions & 5 confirmed skill mapping fixes
runTest("All 59 catalog skills have zero alias collisions and fix the 5 misrouted skills", () => {
  const seenIdentifiers = new Map();
  for (const rm of roadmapsList) {
    const idents = [rm.skillId.toLowerCase(), rm.skillName.toLowerCase(), ...rm.aliases.map((a) => a.toLowerCase())];
    for (const ident of new Set(idents)) {
      assert.equal(
        seenIdentifiers.has(ident),
        false,
        `Collision on '${ident}' between '${seenIdentifiers.get(ident)}' and '${rm.skillId}'`,
      );
      seenIdentifiers.set(ident, rm.skillId);
    }
  }

  assert.equal(findRoadmapBySkill("APIs")?.skillId, "apis");
  assert.equal(findRoadmapBySkill("API")?.skillId, "apis");
  assert.equal(findRoadmapBySkill("REST API")?.skillId, "rest-api");

  assert.equal(findRoadmapBySkill("Artificial Intelligence")?.skillId, "artificial-intelligence");
  assert.equal(findRoadmapBySkill("Machine Learning")?.skillId, "machine-learning");

  assert.equal(findRoadmapBySkill("Deep Learning")?.skillId, "deep-learning");
  assert.equal(findRoadmapBySkill("neural networks")?.skillId, "deep-learning");
  assert.equal(findRoadmapBySkill("PyTorch")?.skillId, "pytorch");

  assert.equal(findRoadmapBySkill("Express")?.skillId, "express");
  assert.equal(findRoadmapBySkill("Express.js")?.skillId, "express");
  assert.equal(findRoadmapBySkill("Node.js")?.skillId, "node-js");

  assert.equal(findRoadmapBySkill("Responsive Design")?.skillId, "responsive-design");
  assert.equal(findRoadmapBySkill("CSS")?.skillId, "css");
});

// 8. Phase 2.2: All 57 audit skills + Backend/Frontend Development resolve cleanly (59/59)
runTest("All 57 active-job audit skills plus Backend/Frontend Development resolve to unique roadmaps", () => {
  const activeJobSkills = [
    "python", "sql", "rest api", "javascript", "react", "java", "css", "node.js",
    "machine learning", "typescript", "git", "linux", "html", "docker", "aws",
    "kubernetes", "scikit-learn", "mongodb", "pytorch", "fastapi",
    "apis", "artificial intelligence", "deep learning", "express", "responsive design",
    "backend development", "frontend development", "algorithms", "data structures",
    "oop", "authentication", "spring boot", "hibernate", "redux",
    "kotlin", "android sdk", "android studio", "firebase", "azure", "gcp",
    "ci/cd", "jenkins", "networking", "network security", "owasp", "siem", "cryptography",
    "excel", "power bi", "statistics", "data visualization", "pandas", "numpy",
    "tensorflow", "mlops", "nlp", "generative ai", "llm", "langchain",
  ];

  assert.equal(activeJobSkills.length, 59);
  const resolvedIds = new Set();
  for (const skill of activeJobSkills) {
    const rm = findRoadmapBySkill(skill);
    assert.ok(rm, `Expected roadmap for active job skill: ${skill}`);
    resolvedIds.add(rm.skillId);
  }
  assert.equal(resolvedIds.size, 59, "All 59 skills must map 1-to-1 to distinct roadmaps");
});

// 9. Phase 2.2: Unknown future skills never misroute and generate structured fallback guidance
runTest("Unknown future skills never misroute to unrelated roadmaps and build valid fallback guidance", () => {
  const unknownSkills = ["GraphQL", "Terraform", "React Native", "Java Swing", "AWS Glue", "Cobol", "C++", "C#"];
  for (const skill of unknownSkills) {
    assert.equal(findRoadmapBySkill(skill), null, `Unexpected roadmap match for unknown skill '${skill}'`);
    assert.equal(isRoadmapAvailable(skill), false);

    const fb = buildFallbackLearningGuidance(skill, ["Python", "Git"], "Emerging Stack", []);
    assert.ok(fb);
    assert.equal(fb.isFallback, true);
    assert.equal(fb.skillName, skill);
    assert.equal(fb.category, "Emerging Stack");
    assert.equal(fb.startingDirections.length, 3);
    assert.equal(fb.verifiedResources.length, 4);
    for (const res of fb.verifiedResources) {
      assert.match(res.url, /^https:\/\//);
    }
  }
});

console.log(`\nSummary: ${passed} test suites passed.`);
