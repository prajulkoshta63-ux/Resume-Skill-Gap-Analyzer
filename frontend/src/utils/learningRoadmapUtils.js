/**
 * Learning Roadmap Utilities
 *
 * Provides skill name normalization, alias matching, candidate prerequisite
 * evaluation, and personalized learning sequence generation.
 */

import { learningRoadmapCatalog } from "../learningRoadmapCatalog.js";

/**
 * Normalizes a raw skill name or query into a canonical identifier.
 * Handles common abbreviations, punctuation, and aliases.
 *
 * @param {string} rawSkill
 * @returns {string} normalized identifier
 */
export const normalizeSkillIdentifier = (rawSkill) => {
  if (!rawSkill || typeof rawSkill !== "string") return "";

  const trimmed = rawSkill.trim().toLowerCase();

  // Common direct alias dictionary
  const aliasMap = {
    py: "python",
    python3: "python",
    "python 3": "python",
    js: "javascript",
    es6: "javascript",
    ecmascript: "javascript",
    ts: "typescript",
    "typed javascript": "typescript",
    reactjs: "react",
    "react.js": "react",
    nodejs: "node-js",
    "node.js": "node-js",
    node: "node-js",
    express: "express",
    "express.js": "express",
    expressjs: "express",
    "fast-api": "fastapi",
    fastapi: "fastapi",
    k8s: "kubernetes",
    kube: "kubernetes",
    sklearn: "scikit-learn",
    "scikit learn": "scikit-learn",
    torch: "pytorch",
    ml: "machine-learning",
    "machine learning": "machine-learning",
    "ai/ml": "machine-learning",
    "artificial intelligence": "artificial-intelligence",
    "deep learning": "deep-learning",
    "neural networks": "deep-learning",
    "generative ai": "generative-ai",
    genai: "generative-ai",
    "power bi": "power-bi",
    powerbi: "power-bi",
    "spring boot": "spring-boot",
    "android sdk": "android-sdk",
    "android studio": "android-studio",
    "network security": "network-security",
    "data structures": "data-structures",
    "data visualization": "data-visualization",
    "ml ops": "mlops",
    "backend development": "backend-development",
    "frontend development": "frontend-development",
    "ci/cd": "ci-cd",
    "ci cd": "ci-cd",
    "restful api": "rest-api",
    "rest api": "rest-api",
    rest: "rest-api",
    "web services": "rest-api",
    apis: "apis",
    api: "apis",
    "amazon web services": "aws",
    ec2: "aws",
    s3: "aws",
    nosql: "mongodb",
    mongoose: "mongodb",
    "mongodb atlas": "mongodb",
    postgres: "sql",
    postgresql: "sql",
    mysql: "sql",
    sqlite: "sql",
    "relational database": "sql",
    html5: "html",
    css3: "css",
    "responsive design": "responsive-design",
    github: "git",
    "version control": "git",
    ubuntu: "linux",
    bash: "linux",
    shell: "linux",
    unix: "linux",
    containerization: "docker",
    containers: "docker",
    dockerfile: "docker",
    "docker compose": "docker",
    "c++": "cpp",
    cpp: "cpp",
    "c#": "csharp",
    "c-sharp": "csharp",
    "c sharp": "csharp",
  };

  if (aliasMap[trimmed]) {
    return aliasMap[trimmed];
  }

  // Fallback: strip punctuation and hyphens
  const cleaned = trimmed
    .replace(/[._/\\#]/g, "-")
    .replace(/[^a-z0-9-]/g, "")
    .replace(/-+/g, "-")
    .replace(/^-|-$/g, "");

  if (aliasMap[cleaned]) {
    return aliasMap[cleaned];
  }

  return cleaned || trimmed;
};

/**
 * Searches the catalog for a skill roadmap matching the skill name or any alias.
 *
 * @param {string} skillName
 * @param {object} [catalog=learningRoadmapCatalog]
 * @returns {object|null} Roadmap object or null if not found
 */
export const findRoadmapBySkill = (
  skillName,
  catalog = learningRoadmapCatalog,
) => {
  if (!skillName || !catalog) return null;

  const rawKey = String(skillName).trim().toLowerCase();
  const normalizedKey = normalizeSkillIdentifier(rawKey);

  // 1. Direct match on skillId
  if (catalog[rawKey]) {
    return catalog[rawKey];
  }
  if (catalog[normalizedKey]) {
    return catalog[normalizedKey];
  }

  // 2. Match against skillName or aliases array
  for (const roadmap of Object.values(catalog)) {
    if (roadmap.skillName.toLowerCase() === rawKey) {
      return roadmap;
    }
    if (roadmap.skillName.toLowerCase() === normalizedKey) {
      return roadmap;
    }

    if (Array.isArray(roadmap.aliases)) {
      const hasAlias = roadmap.aliases.some((alias) => {
        const aLow = alias.toLowerCase();
        return aLow === rawKey || aLow === normalizedKey;
      });
      if (hasAlias) {
        return roadmap;
      }
    }
  }

  return null;
};

/**
 * Evaluates candidate's matched skills against the roadmap's prerequisites.
 *
 * @param {object} roadmap
 * @param {string[]} [matchedSkills=[]]
 * @returns {object} Evaluation results
 */
export const checkPrerequisites = (roadmap, matchedSkills = []) => {
  if (!roadmap || !Array.isArray(roadmap.prerequisites)) {
    return {
      hasPrerequisites: false,
      allSatisfied: true,
      evaluations: [],
      satisfiedPrerequisites: [],
      unsatisfiedPrerequisites: [],
    };
  }

  const normalizedMatchedSet = new Set(
    (matchedSkills || [])
      .map((s) => normalizeSkillIdentifier(s))
      .filter(Boolean),
  );

  // Also include original lowercased matched strings
  const rawMatchedSet = new Set(
    (matchedSkills || []).map((s) => String(s).trim().toLowerCase()),
  );

  const evaluations = roadmap.prerequisites.map((prereq) => {
    const prereqId = prereq.skillId.toLowerCase();
    const prereqName = prereq.skillName.toLowerCase();

    const isSatisfied =
      normalizedMatchedSet.has(prereqId) ||
      rawMatchedSet.has(prereqId) ||
      rawMatchedSet.has(prereqName);

    return {
      skillId: prereq.skillId,
      skillName: prereq.skillName,
      whyNeeded: prereq.whyNeeded,
      isSatisfied,
      statusMessage: isSatisfied
        ? `Prerequisite Satisfied: You already demonstrate proficiency in ${prereq.skillName} on your resume.`
        : `Recommended First: Building a foundation in ${prereq.skillName} will accelerate your learning.`,
    };
  });

  const satisfiedPrerequisites = evaluations.filter((e) => e.isSatisfied);
  const unsatisfiedPrerequisites = evaluations.filter((e) => !e.isSatisfied);

  return {
    hasPrerequisites: evaluations.length > 0,
    allSatisfied: unsatisfiedPrerequisites.length === 0,
    evaluations,
    satisfiedPrerequisites,
    unsatisfiedPrerequisites,
  };
};

/**
 * Generates a personalized learning sequence taking into account matched prerequisites.
 * If prerequisites are satisfied, introductory lessons are marked as accelerated.
 *
 * @param {object} roadmap
 * @param {string[]} [matchedSkills=[]]
 * @returns {object|null}
 */
export const getPersonalizedLearningSequence = (
  roadmap,
  matchedSkills = [],
) => {
  if (!roadmap) return null;

  const prereqEval = checkPrerequisites(roadmap, matchedSkills);
  const isAccelerated = prereqEval.satisfiedPrerequisites.length > 0;

  let accelerationSummary = "";
  if (isAccelerated) {
    const satisfiedNames = prereqEval.satisfiedPrerequisites
      .map((p) => p.skillName)
      .join(", ");
    accelerationSummary = `Because you already demonstrate proficiency in ${satisfiedNames}, you can skip generic language syntax setup and accelerate directly to ${roadmap.skillName}'s core architecture, conventions, and implementation.`;
  } else if (prereqEval.hasPrerequisites) {
    const unsatisfiedNames = prereqEval.unsatisfiedPrerequisites
      .map((p) => p.skillName)
      .join(", ");
    accelerationSummary = `Notice: Familiarity with ${unsatisfiedNames} is recommended before deep-diving into advanced ${roadmap.skillName} topics. Follow the roadmap from Stage 1 to build confidence.`;
  } else {
    accelerationSummary = `Follow the progressive 3-stage roadmap below to build production-grade proficiency in ${roadmap.skillName}.`;
  }

  // Build personalized milestones
  const milestones = [];
  if (isAccelerated) {
    prereqEval.satisfiedPrerequisites.forEach((p) => {
      milestones.push({
        title: `Prerequisite Verified: ${p.skillName}`,
        isCompleted: true,
        description: `Verified from your analyzed resume. Foundational syntax and basic programming concepts can be safely bypassed.`,
      });
    });
  }

  roadmap.learningStages.forEach((stage) => {
    milestones.push({
      title: stage.stageName,
      isCompleted: false,
      objectives: stage.learningObjectives,
      actionGoal: stage.completionCriteria,
      topics: stage.orderedTopics,
      exercises: stage.practicalExercises,
    });
  });

  return {
    roadmap,
    prerequisiteEvaluation: prereqEval,
    isAccelerated,
    accelerationSummary,
    milestones,
    suggestedProjects: roadmap.projects || [],
    knowledgeCheck: roadmap.knowledgeCheck || null,
  };
};

/**
 * Checks whether a rich roadmap exists for the given skill name.
 *
 * @param {string} skillName
 * @returns {boolean}
 */
export const isRoadmapAvailable = (skillName) => {
  return findRoadmapBySkill(skillName) !== null;
};

/**
 * Builds structured, non-misleading fallback learning guidance for any
 * uncatalogued or future skill using only verified general search/topic URLs
 * and the exact target skill name (never redirecting to an unrelated roadmap).
 *
 * @param {string} skillName
 * @param {string[]} [matchedSkills=[]]
 * @param {string} [category="Core Technical"]
 * @param {string[]} [matchedSuggestions=[]]
 * @returns {object|null}
 */
export const buildFallbackLearningGuidance = (
  skillName,
  matchedSkills = [],
  category = "Core Technical",
  matchedSuggestions = [],
) => {
  const displayName = String(skillName || "").trim();
  if (!displayName) return null;

  const encoded = encodeURIComponent(displayName);
  const ytQuery = encodeURIComponent(`${displayName} tutorial full course`);
  const foundationNote =
    Array.isArray(matchedSkills) && matchedSkills.length > 0
      ? `Build on your existing strengths (${matchedSkills.slice(0, 3).join(", ")}) while exploring ${displayName} fundamentals and architecture.`
      : `Start with ${displayName} fundamentals, official syntax/usage guides, and a small tested implementation.`;

  const personalizedSuggestion =
    Array.isArray(matchedSuggestions) && matchedSuggestions.length > 0
      ? matchedSuggestions[0]
      : `Add verifiable ${displayName} experience under Skills and support it with a concrete implementation or measurable outcome relevant to the target role.`;

  return {
    isFallback: true,
    skillName: displayName,
    category: category || "Core Technical",
    personalizedSuggestion,
    foundationNote,
    startingDirections: [
      `Stage 1 — Core Foundations: Study ${displayName} core concepts, installation, and primary reference documentation.`,
      `Stage 2 — Guided Practice: Build a small working prototype with ${displayName} and verify edge cases cleanly.`,
      `Stage 3 — Resume Evidence: Document your ${displayName} project structure, tests, and observable deliverables clearly.`,
    ],
    verifiedResources: [
      {
        label: `MDN Docs Search: ${displayName}`,
        kind: "Documentation Search",
        url: `https://developer.mozilla.org/en-US/search?q=${encoded}`,
      },
      {
        label: `freeCodeCamp Guides: ${displayName}`,
        kind: "Free Tutorials",
        url: `https://www.freecodecamp.org/news/search/?query=${encoded}`,
      },
      {
        label: `GitHub Repositories: ${displayName}`,
        kind: "Open-Source Examples",
        url: `https://github.com/search?q=${encoded}&type=repositories`,
      },
      {
        label: `YouTube Courses: ${displayName}`,
        kind: "Video Search",
        url: `https://www.youtube.com/results?search_query=${ytQuery}`,
      },
    ],
    resumeTip: `Include ${displayName} under Technical Skills alongside a concise bullet describing what you built and tested (avoid claiming unverified proficiency).`,
  };
};
