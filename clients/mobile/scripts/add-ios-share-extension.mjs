#!/usr/bin/env node
// Idempotently wire the Open Notebook additions into ios/App/App.xcodeproj:
//   - App target: SharedConfigPlugin.swift, MainViewController.swift,
//     Shared/SharedStore.swift, App.entitlements (CODE_SIGN_ENTITLEMENTS);
//   - a "ShareExtension" app-extension target (ShareExtension/*.swift +
//     Shared/SharedStore.swift), embedded into the app ("Embed Foundation
//     Extensions") with a target dependency.
//
// The source files themselves are copied by scripts/apply-native.mjs.
// Object ids are derived from stable labels, so running this again finds the
// objects it already added and changes nothing.
//
// Usage: node scripts/add-ios-share-extension.mjs [--check]

import { createHash } from 'node:crypto';
import { existsSync, readFileSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const xcode = require('xcode');

const root = join(dirname(fileURLToPath(import.meta.url)), '..');
const pbxPath = join(root, 'ios', 'App', 'App.xcodeproj', 'project.pbxproj');
const checkOnly = process.argv.includes('--check');

if (!existsSync(pbxPath)) {
  console.error(`No Xcode project at ${pbxPath}. Run "npx cap add ios" first.`);
  process.exit(1);
}

const EXT_NAME = 'ShareExtension';
const before = readFileSync(pbxPath, 'utf8');
const project = xcode.project(pbxPath);
project.parseSync();
const objects = project.hash.project.objects;

// ---------------------------------------------------------------- helpers

/** Stable 24-hex-digit id for a label (prefixed so it cannot clash with Xcode's ids). */
const uid = (label) => `0B${createHash('sha1').update(`open-notebook:${label}`).digest('hex').slice(0, 22).toUpperCase()}`;

/** Quote a value the way pbxproj needs it. */
const q = (value) => (/^[A-Za-z0-9_./]+$/.test(String(value)) ? String(value) : `"${String(value).replace(/\\/g, '\\\\').replace(/"/g, '\\"')}"`);

const section = (isa) => (objects[isa] ??= {});

function ensureObject(isa, id, comment, body) {
  const sec = section(isa);
  if (!sec[id]) {
    sec[id] = { isa, ...body };
    if (comment) sec[`${id}_comment`] = comment;
  }
  return sec[id];
}

function ensureListItem(list, value, comment) {
  if (!list.some((entry) => (typeof entry === 'object' ? entry.value : entry) === value)) {
    list.push(comment ? { value, comment } : value);
  }
}

function findByName(isa, name) {
  const sec = section(isa);
  for (const [id, obj] of Object.entries(sec)) {
    if (id.endsWith('_comment') || typeof obj !== 'object') continue;
    if (String(obj.name).replace(/^"|"$/g, '') === name) return [id, obj];
  }
  return [undefined, undefined];
}

function findPhase(target, isa) {
  for (const phase of target.buildPhases) {
    const obj = section(isa)[phase.value];
    if (obj) return [phase.value, obj];
  }
  return [undefined, undefined];
}

function fileRef(label, path, type, extra = {}) {
  const id = uid(`fileref:${label}`);
  ensureObject('PBXFileReference', id, path.split('/').pop(), {
    lastKnownFileType: type,
    path: q(path),
    sourceTree: '"<group>"',
    ...extra,
  });
  return id;
}

function buildFile(label, refId, name, phaseName, extra = {}) {
  const id = uid(`buildfile:${label}:${phaseName}`);
  ensureObject('PBXBuildFile', id, `${name} in ${phaseName}`, {
    fileRef: refId,
    fileRef_comment: name,
    ...extra,
  });
  return id;
}

// ---------------------------------------------------------------- locate the app

const [projectId, pbxProject] = Object.entries(section('PBXProject')).find(([k]) => !k.endsWith('_comment'));
const [, appTarget] = findByName('PBXNativeTarget', 'App');
if (!appTarget) throw new Error('No "App" target in the Xcode project.');
const mainGroup = section('PBXGroup')[pbxProject.mainGroup];
const appGroup = mainGroup.children
  .map((child) => section('PBXGroup')[child.value])
  .find((group) => group && String(group.path).replace(/^"|"$/g, '') === 'App');
if (!appGroup) throw new Error('No "App" group in the Xcode project.');
const productsGroup = section('PBXGroup')[pbxProject.productRefGroup];
const [appSourcesId] = findPhase(appTarget, 'PBXSourcesBuildPhase');
const appSources = section('PBXSourcesBuildPhase')[appSourcesId];

// Keep Xcode's zero-padded version numbers that the parser turns into integers.
for (const key of ['LastSwiftUpdateCheck', 'LastUpgradeCheck']) {
  const v = pbxProject.attributes?.[key];
  if (typeof v === 'number' && v < 1000) pbxProject.attributes[key] = String(v).padStart(4, '0');
}

// App build settings (bundle id is the base for the extension's id).
const appConfigs = section('XCConfigurationList')[appTarget.buildConfigurationList].buildConfigurations.map(
  (c) => section('XCBuildConfiguration')[c.value],
);
const appBundleId = String(appConfigs[0].buildSettings.PRODUCT_BUNDLE_IDENTIFIER).replace(/^"|"$/g, '');
const deploymentTarget = String(appConfigs[0].buildSettings.IPHONEOS_DEPLOYMENT_TARGET ?? '16.0').replace(/^"|"$/g, '');

// ---------------------------------------------------------------- App target additions

const appFiles = [
  ['SharedConfigPlugin.swift', 'sourcecode.swift'],
  ['MainViewController.swift', 'sourcecode.swift'],
];
for (const [name, type] of appFiles) {
  const ref = fileRef(`App/${name}`, name, type);
  ensureListItem(appGroup.children, ref, name);
  ensureListItem(appSources.files, buildFile(`App/${name}`, ref, name, 'Sources'), `${name} in Sources`);
}
const appEntRef = fileRef('App/App.entitlements', 'App.entitlements', 'text.plist.entitlements');
ensureListItem(appGroup.children, appEntRef, 'App.entitlements');
for (const config of appConfigs) config.buildSettings.CODE_SIGN_ENTITLEMENTS = 'App/App.entitlements';

// Shared group (compiled into both targets)
const sharedGroupId = uid('group:Shared');
const sharedStoreRef = fileRef('Shared/SharedStore.swift', 'SharedStore.swift', 'sourcecode.swift');
ensureObject('PBXGroup', sharedGroupId, 'Shared', {
  children: [{ value: sharedStoreRef, comment: 'SharedStore.swift' }],
  path: 'Shared',
  sourceTree: '"<group>"',
});
ensureListItem(mainGroup.children, sharedGroupId, 'Shared');
ensureListItem(
  appSources.files,
  buildFile('Shared/SharedStore.swift:App', sharedStoreRef, 'SharedStore.swift', 'Sources'),
  'SharedStore.swift in Sources',
);

// ---------------------------------------------------------------- Share extension target

const extFiles = ['ShareViewController.swift', 'ShareClassifier.swift', 'OpenNotebookClient.swift'];
const extGroupId = uid('group:ShareExtension');
const extChildren = [];
for (const name of extFiles) extChildren.push({ value: fileRef(`ShareExtension/${name}`, name, 'sourcecode.swift'), comment: name });
const extInfoRef = fileRef('ShareExtension/Info.plist', 'Info.plist', 'text.plist.xml');
const extEntRef = fileRef('ShareExtension/ShareExtension.entitlements', 'ShareExtension.entitlements', 'text.plist.entitlements');
extChildren.push({ value: extInfoRef, comment: 'Info.plist' }, { value: extEntRef, comment: 'ShareExtension.entitlements' });
ensureObject('PBXGroup', extGroupId, EXT_NAME, { children: extChildren, path: EXT_NAME, sourceTree: '"<group>"' });
ensureListItem(mainGroup.children, extGroupId, EXT_NAME);

// Product
const productId = uid('product:ShareExtension.appex');
ensureObject('PBXFileReference', productId, `${EXT_NAME}.appex`, {
  explicitFileType: '"wrapper.app-extension"',
  includeInIndex: 0,
  path: `${EXT_NAME}.appex`,
  sourceTree: 'BUILT_PRODUCTS_DIR',
});
ensureListItem(productsGroup.children, productId, `${EXT_NAME}.appex`);

// Build phases
const extSourcesId = uid('phase:ShareExtension:Sources');
const extSourceFiles = extFiles.map((name, i) => ({
  value: buildFile(`ShareExtension/${name}`, extChildren[i].value, name, 'Sources'),
  comment: `${name} in Sources`,
}));
extSourceFiles.push({
  value: buildFile('Shared/SharedStore.swift:ShareExtension', sharedStoreRef, 'SharedStore.swift', 'Sources'),
  comment: 'SharedStore.swift in Sources',
});
ensureObject('PBXSourcesBuildPhase', extSourcesId, 'Sources', {
  buildActionMask: 2147483647,
  files: extSourceFiles,
  runOnlyForDeploymentPostprocessing: 0,
});
const extFrameworksId = uid('phase:ShareExtension:Frameworks');
ensureObject('PBXFrameworksBuildPhase', extFrameworksId, 'Frameworks', {
  buildActionMask: 2147483647,
  files: [],
  runOnlyForDeploymentPostprocessing: 0,
});
const extResourcesId = uid('phase:ShareExtension:Resources');
ensureObject('PBXResourcesBuildPhase', extResourcesId, 'Resources', {
  buildActionMask: 2147483647,
  files: [],
  runOnlyForDeploymentPostprocessing: 0,
});

// Build configurations
const extSettings = (debug) => ({
  CLANG_ENABLE_MODULES: 'YES',
  CODE_SIGN_ENTITLEMENTS: 'ShareExtension/ShareExtension.entitlements',
  CODE_SIGN_STYLE: 'Automatic',
  CURRENT_PROJECT_VERSION: 1,
  GENERATE_INFOPLIST_FILE: 'NO',
  INFOPLIST_FILE: 'ShareExtension/Info.plist',
  IPHONEOS_DEPLOYMENT_TARGET: q(deploymentTarget),
  LD_RUNPATH_SEARCH_PATHS: ['"$(inherited)"', '"@executable_path/Frameworks"', '"@executable_path/../../Frameworks"'],
  MARKETING_VERSION: '1.0',
  PRODUCT_BUNDLE_IDENTIFIER: q(`${appBundleId}.${EXT_NAME}`),
  PRODUCT_NAME: '"$(TARGET_NAME)"',
  SKIP_INSTALL: 'YES',
  SWIFT_ACTIVE_COMPILATION_CONDITIONS: debug ? 'DEBUG' : '""',
  SWIFT_VERSION: '5.0',
  TARGETED_DEVICE_FAMILY: '"1,2"',
  APPLICATION_EXTENSION_API_ONLY: 'YES',
});
const extDebugId = uid('config:ShareExtension:Debug');
const extReleaseId = uid('config:ShareExtension:Release');
ensureObject('XCBuildConfiguration', extDebugId, 'Debug', { buildSettings: extSettings(true), name: 'Debug' });
ensureObject('XCBuildConfiguration', extReleaseId, 'Release', { buildSettings: extSettings(false), name: 'Release' });
// Keep the bundle id in step with the app's if the owner changed it.
for (const id of [extDebugId, extReleaseId]) {
  section('XCBuildConfiguration')[id].buildSettings.PRODUCT_BUNDLE_IDENTIFIER = q(`${appBundleId}.${EXT_NAME}`);
}
const extConfigListId = uid('configlist:ShareExtension');
ensureObject('XCConfigurationList', extConfigListId, `Build configuration list for PBXNativeTarget "${EXT_NAME}"`, {
  buildConfigurations: [
    { value: extDebugId, comment: 'Debug' },
    { value: extReleaseId, comment: 'Release' },
  ],
  defaultConfigurationIsVisible: 0,
  defaultConfigurationName: 'Release',
});

// Target
const extTargetId = uid('target:ShareExtension');
ensureObject('PBXNativeTarget', extTargetId, EXT_NAME, {
  buildConfigurationList: extConfigListId,
  buildConfigurationList_comment: `Build configuration list for PBXNativeTarget "${EXT_NAME}"`,
  buildPhases: [
    { value: extSourcesId, comment: 'Sources' },
    { value: extFrameworksId, comment: 'Frameworks' },
    { value: extResourcesId, comment: 'Resources' },
  ],
  buildRules: [],
  dependencies: [],
  name: EXT_NAME,
  productName: EXT_NAME,
  productReference: productId,
  productReference_comment: `${EXT_NAME}.appex`,
  productType: '"com.apple.product-type.app-extension"',
});
ensureListItem(pbxProject.targets, extTargetId, EXT_NAME);
pbxProject.attributes.TargetAttributes ??= {};
pbxProject.attributes.TargetAttributes[extTargetId] ??= { CreatedOnToolsVersion: '16.0' };

// Embed into the app + dependency
const embedFileId = buildFile('product:ShareExtension.appex', productId, `${EXT_NAME}.appex`, 'Embed Foundation Extensions', {
  settings: { ATTRIBUTES: ['RemoveHeadersOnCopy'] },
});
const embedPhaseId = uid('phase:App:EmbedFoundationExtensions');
ensureObject('PBXCopyFilesBuildPhase', embedPhaseId, 'Embed Foundation Extensions', {
  buildActionMask: 2147483647,
  dstPath: '""',
  dstSubfolderSpec: 13,
  files: [{ value: embedFileId, comment: `${EXT_NAME}.appex in Embed Foundation Extensions` }],
  name: '"Embed Foundation Extensions"',
  runOnlyForDeploymentPostprocessing: 0,
});
ensureListItem(appTarget.buildPhases, embedPhaseId, 'Embed Foundation Extensions');

const proxyId = uid('proxy:ShareExtension');
ensureObject('PBXContainerItemProxy', proxyId, 'PBXContainerItemProxy', {
  containerPortal: projectId,
  containerPortal_comment: 'Project object',
  proxyType: 1,
  remoteGlobalIDString: extTargetId,
  remoteInfo: EXT_NAME,
});
const dependencyId = uid('dependency:ShareExtension');
ensureObject('PBXTargetDependency', dependencyId, 'PBXTargetDependency', {
  target: extTargetId,
  target_comment: EXT_NAME,
  targetProxy: proxyId,
  targetProxy_comment: 'PBXContainerItemProxy',
});
ensureListItem(appTarget.dependencies, dependencyId, 'PBXTargetDependency');

// ---------------------------------------------------------------- write

// Sections in Xcode's (alphabetical) order.
const sorted = {};
for (const key of Object.keys(objects).sort()) sorted[key] = objects[key];
project.hash.project.objects = sorted;

const after = project.writeSync();
if (after === before) {
  console.log('Xcode project already contains the Open Notebook share extension; nothing to do.');
} else if (checkOnly) {
  console.error('Xcode project is missing the share extension wiring. Run: npm run native:apply');
  process.exit(1);
} else {
  writeFileSync(pbxPath, after);
  console.log(`Updated ios/App/App.xcodeproj/project.pbxproj (App additions + ${EXT_NAME} target, extension id ${appBundleId}.${EXT_NAME}).`);
}
