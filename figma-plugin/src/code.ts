/// <reference types="@figma/plugin-typings" />

figma.showUI(__html__, { width: 360, height: 520 });

type ProtocolRequest = {
  type:
    | 'get_document'
    | 'get_selection'
    | 'get_node'
    | 'get_nodes'
    | 'get_styles'
    | 'get_metadata'
    | 'get_design_context'
    | 'get_variable_defs'
    | 'get_screenshot';
  requestId: string;
  nodeIds?: string[];
  params?: {
    format?: 'PNG' | 'SVG' | 'JPG' | 'PDF';
    scale?: number;
    depth?: number;
    includeInvisible?: boolean;
  };
};

function serializeVariableValue(value: VariableValue): unknown {
  if (typeof value === 'object' && value !== null) {
    if ('type' in value && value.type === 'VARIABLE_ALIAS') {
      return { type: 'VARIABLE_ALIAS', id: value.id };
    }
    if ('r' in value && 'g' in value && 'b' in value) {
      const color = value as RGBA;
      return {
        type: 'COLOR',
        r: color.r,
        g: color.g,
        b: color.b,
        a: 'a' in color ? color.a : 1,
      };
    }
  }
  return value;
}

function mapFontWeight(style: string): string {
  const value = style.toLowerCase();
  if (value.includes('thin') || value.includes('hairline')) return '100';
  if (value.includes('extralight') || value.includes('ultra light') || value.includes('extra light')) return '200';
  if (value.includes('light')) return '300';
  if (value.includes('regular') || value.includes('normal')) return '400';
  if (value.includes('medium')) return '500';
  if (value.includes('semibold') || value.includes('semi bold') || value.includes('demibold')) return '600';
  if (value.includes('extrabold') || value.includes('extra bold') || value.includes('ultra bold')) return '800';
  if (value.includes('bold')) return '700';
  if (value.includes('black') || value.includes('heavy')) return '900';
  return '400';
}

async function getLocalStyles(): Promise<Record<string, unknown>> {
  const [paintStyles, textStyles, effectStyles, gridStyles] = await Promise.all([
    figma.getLocalPaintStylesAsync(),
    figma.getLocalTextStylesAsync(),
    figma.getLocalEffectStylesAsync(),
    figma.getLocalGridStylesAsync(),
  ]);

  return {
    paints: paintStyles.map((style) => ({
      id: style.id,
      name: style.name,
      description: style.description,
      paints: style.paints,
    })),
    text: textStyles.map((style) => {
      const lineHeight = style.lineHeight as LineHeight;
      const letterSpacing = style.letterSpacing as LetterSpacing;
      return {
        id: style.id,
        name: style.name,
        description: style.description,
        fontFamily: style.fontName.family,
        fontWeight: mapFontWeight(style.fontName.style),
        fontStyle: style.fontName.style.toLowerCase().includes('italic') ? 'italic' : undefined,
        fontSize: style.fontSize,
        lineHeight: lineHeight.unit === 'PIXELS'
          ? `${lineHeight.value}px`
          : lineHeight.unit === 'PERCENT'
            ? `${Math.round(lineHeight.value)}%`
            : undefined,
        letterSpacing: letterSpacing.unit === 'PIXELS' && letterSpacing.value !== 0
          ? `${letterSpacing.value}px`
          : letterSpacing.unit === 'PERCENT' && letterSpacing.value !== 0
            ? `${letterSpacing.value}%`
            : undefined,
        textCase: style.textCase !== 'ORIGINAL' ? style.textCase : undefined,
        textDecoration: style.textDecoration !== 'NONE' ? style.textDecoration : undefined,
      };
    }),
    effects: effectStyles.map((style) => ({
      id: style.id,
      name: style.name,
      description: style.description,
      effects: style.effects,
    })),
    grids: gridStyles.map((style) => ({
      id: style.id,
      name: style.name,
      description: style.description,
      layoutGrids: style.layoutGrids,
    })),
  };
}

async function getVariableDefinitions(): Promise<Record<string, unknown>> {
  const collections = await figma.variables.getLocalVariableCollectionsAsync();
  const collectionData = await Promise.all(collections.map(async (collection) => {
    const variables = await Promise.all(
      collection.variableIds.map((id) => figma.variables.getVariableByIdAsync(id)),
    );
    return {
      id: collection.id,
      name: collection.name,
      modes: collection.modes.map((mode) => ({ modeId: mode.modeId, name: mode.name })),
      defaultModeId: collection.defaultModeId,
      variables: variables
        .filter((variable): variable is Variable => variable !== null)
        .map((variable) => ({
          id: variable.id,
          name: variable.name,
          description: variable.description,
          resolvedType: variable.resolvedType,
          scopes: variable.scopes,
          valuesByMode: Object.entries(variable.valuesByMode).reduce<Record<string, unknown>>(
            (values, [modeId, value]) => {
              values[modeId] = serializeVariableValue(value);
              return values;
            },
            {},
          ),
        })),
    };
  }));
  return { collections: collectionData };
}

function metadataNode(node: any, depth: number, currentDepth = 0): Record<string, unknown> {
  const result: Record<string, unknown> = {
    id: node.id,
    name: node.name,
    type: node.type,
  };
  if (typeof node.x === 'number' && typeof node.y === 'number') {
    result.x = Math.round(node.x);
    result.y = Math.round(node.y);
  }
  if (typeof node.width === 'number' && typeof node.height === 'number') {
    result.width = Math.round(node.width);
    result.height = Math.round(node.height);
  }
  if (Array.isArray(node.children)) {
    if (currentDepth < depth) {
      result.children = node.children.map((child: any) => metadataNode(child, depth, currentDepth + 1));
    } else {
      result.childCount = node.children.length;
    }
  }
  return result;
}

async function handleProtocolRequest(request: ProtocolRequest): Promise<Record<string, unknown>> {
  const params = request.params ?? {};
  const includeInvisible = params.includeInvisible ?? false;
  const depth = params.depth ?? 3;

  switch (request.type) {
    case 'get_document':
      return { data: serializeNode(figma.currentPage as any, depth, includeInvisible) };
    case 'get_selection':
      return {
        data: figma.currentPage.selection
          .map((node) => serializeNode(node, depth, includeInvisible))
          .filter((node): node is NonNullable<ReturnType<typeof serializeNode>> => node !== null),
      };
    case 'get_node': {
      const nodeId = request.nodeIds?.[0];
      if (!nodeId) throw new Error('nodeIds is required for get_node');
      const node = await figma.getNodeByIdAsync(nodeId);
      if (!node || node.type === 'DOCUMENT') throw new Error(`Node not found: ${nodeId}`);
      return { data: serializeNode(node as any, depth, includeInvisible) };
    }
    case 'get_nodes': {
      if (!request.nodeIds?.length) throw new Error('nodeIds is required for get_nodes');
      const nodes = await Promise.all(request.nodeIds.map(async (nodeId) => {
        const node = await figma.getNodeByIdAsync(nodeId);
        return node && node.type !== 'DOCUMENT'
          ? serializeNode(node as any, depth, includeInvisible)
          : { id: nodeId, error: `Node not found: ${nodeId}` };
      }));
      return { data: nodes };
    }
    case 'get_styles':
      return { data: await getLocalStyles() };
    case 'get_variable_defs':
      return { data: await getVariableDefinitions() };
    case 'get_metadata': {
      const selection = figma.currentPage.selection;
      const nodes = selection.length > 0
        ? selection.map((node) => metadataNode(node, depth))
        : [metadataNode(figma.currentPage, depth)];
      return {
        data: {
          fileName: figma.root.name,
          currentPageId: figma.currentPage.id,
          currentPageName: figma.currentPage.name,
          pageCount: figma.root.children.length,
          pages: figma.root.children.map((page) => ({ id: page.id, name: page.name })),
          selectionCount: selection.length,
          nodes,
        },
      };
    }
    case 'get_design_context': {
      const requested = request.nodeIds?.length
        ? await Promise.all(request.nodeIds.map((nodeId) => figma.getNodeByIdAsync(nodeId)))
        : figma.currentPage.selection.length > 0
          ? [...figma.currentPage.selection]
          : [figma.currentPage as any];
      const context = requested
        .filter((node): node is any => node !== null && node.type !== 'DOCUMENT')
        .map((node) => serializeNode(node, depth, includeInvisible))
        .filter((node): node is NonNullable<ReturnType<typeof serializeNode>> => node !== null);
      return {
        data: {
          fileName: figma.root.name,
          currentPage: { id: figma.currentPage.id, name: figma.currentPage.name },
          selectionCount: context.length,
          context,
        },
      };
    }
    case 'get_screenshot': {
      const format = params.format ?? 'PNG';
      const scale = params.scale ?? 2;
      const requested = request.nodeIds?.length
        ? await Promise.all(request.nodeIds.map((nodeId) => figma.getNodeByIdAsync(nodeId)))
        : [...figma.currentPage.selection];
      const nodes = requested.filter((node): node is any => node !== null && node.type !== 'DOCUMENT' && node.type !== 'PAGE');
      if (nodes.length === 0) throw new Error('No nodes to export. Select nodes or provide nodeIds.');

      const exports = await Promise.all(nodes.map(async (node) => {
        const settings: ExportSettings = format === 'SVG'
          ? { format: 'SVG', svgIdAttribute: true }
          : format === 'PDF'
            ? { format: 'PDF' }
            : { format: format === 'JPG' ? 'JPG' : 'PNG', constraint: { type: 'SCALE', value: scale } };
        const bytes = await node.exportAsync(settings);
        return {
          nodeId: node.id,
          nodeName: node.name,
          format,
          base64: figma.base64Encode(bytes),
          width: format === 'SVG' || format === 'PDF' ? node.width : Math.round(node.width * scale),
          height: format === 'SVG' || format === 'PDF' ? node.height : Math.round(node.height * scale),
          originalWidth: node.width,
          originalHeight: node.height,
        };
      }));
      return { data: { exports } };
    }
    default:
      throw new Error(`Unknown request type: ${request.type}`);
  }
}

// ─────────────────────────────────────────────────────────────────────────────
// Keys carried from every node in the metadata tree
// ─────────────────────────────────────────────────────────────────────────────
const LAYOUT_KEYS = new Set([
  // identity
  'id','name','type','description',
  // geometry
  'x','y','width','height','rotation',
  'minWidth','minHeight','maxWidth','maxHeight',
  // fills / strokes / effects
  'fills','strokes','strokeWeight','strokeAlign','strokeDashes',
  'effects','blendMode','opacity','isMask',
  // corners
  'cornerRadius','cornerSmoothing',
  'topLeftRadius','topRightRadius','bottomLeftRadius','bottomRightRadius',
  // auto layout
  'layoutMode','layoutWrap','layoutGrow','layoutAlign','layoutPositioning',
  'primaryAxisSizingMode','counterAxisSizingMode',
  'primaryAxisAlignItems','counterAxisAlignItems','counterAxisAlignContent',
  'paddingLeft','paddingRight','paddingTop','paddingBottom',
  'itemSpacing','counterAxisSpacing',
  'itemReverseZIndex','strokesIncludedInLayout',
  // frame
  'clipsContent','overflowDirection',
  // constraints
  'constraints',
  // typography (TEXT nodes)
  'characters','textAlignHorizontal','textAlignVertical',
  'textAutoResize','textTruncation','maxLines',
  'fontSize','fontName','fontWeight','lineHeightPx',
  'letterSpacing','textDecoration','textCase',
  // component
  'componentId','componentPropertyDefinitions','variantProperties',
  // visibility
  'visible','locked',
  // export
  'exportSettings',
  // scroll
  'scrollBehavior',
]);

// ─────────────────────────────────────────────────────────────────────────────
// Helpers
// ─────────────────────────────────────────────────────────────────────────────

/** Recursively extract a node, carrying all LAYOUT_KEYS + bound variables */
function extractNode(node: any, depth = 0): any {
  const result: any = {};
  for (const key of LAYOUT_KEYS) {
    if (node[key] !== undefined) result[key] = node[key];
  }
  // Bound design-token variables (e.g. fill color bound to a variable)
  if (node.boundVariables && Object.keys(node.boundVariables).length > 0) {
    result.boundVariables = node.boundVariables;
  }
  // Named styles applied to this node
  if (node.fillStyleId)   result.fillStyleId   = node.fillStyleId;
  if (node.strokeStyleId) result.strokeStyleId = node.strokeStyleId;
  if (node.effectStyleId) result.effectStyleId = node.effectStyleId;
  if (node.gridStyleId)   result.gridStyleId   = node.gridStyleId;
  if (node.textStyleId)   result.textStyleId   = node.textStyleId;

  // Prototype interactions / reactions
  if (Array.isArray(node.reactions) && node.reactions.length > 0) {
    result.reactions = node.reactions.map((r: any) => ({
      trigger: r.trigger ?? null,
      actions: r.actions ?? r.action ? [r.action] : [],
    }));
  }

  if (depth < 6 && Array.isArray(node.children) && node.children.length > 0) {
    result.children = node.children.map((c: any) => extractNode(c, depth + 1));
  }
  return result;
}

/** Extract all variants from a COMPONENT_SET including full property matrix */
function extractVariants(cs: ComponentSetNode): any[] {
  return cs.children.map((v: any) => ({
    id: v.id,
    name: v.name,
    variantProperties: v.variantProperties ?? {},
    width: v.width,
    height: v.height,
    description: v.description ?? '',
    fills: v.fills,
  }));
}

/** Extract component property definitions (type, defaultValue, etc.) */
function extractComponentProps(node: any): Record<string, any> {
  try {
    return node.componentPropertyDefinitions ?? {};
  } catch (_) { return {}; }
}

/** Extract resolved instance property values */
function extractInstanceProps(node: any): Record<string, any> {
  try {
    return node.componentProperties ?? {};
  } catch (_) { return {}; }
}

/** Extract dev-mode annotations */
function extractAnnotations(node: SceneNode): any[] {
  try {
    const anns = (node as any).annotations;
    if (!Array.isArray(anns)) return [];
    return anns.map((a: any) => ({
      label: a.label ?? '',
      properties: a.properties ?? [],
    }));
  } catch (_) { return []; }
}

/** Resolve a variable alias to its value across all modes */
function resolveVariable(v: Variable): any {
  const modeValues: Record<string, any> = {};
  for (const [modeId, val] of Object.entries(v.valuesByMode)) {
    modeValues[modeId] = val;
  }
  return {
    id: v.id,
    name: v.name,
    resolvedType: v.resolvedType,
    description: v.description,
    scopes: v.scopes,
    valuesByMode: modeValues,
  };
}

// ─────────────────────────────────────────────────────────────────────────────
// Main extraction
// ─────────────────────────────────────────────────────────────────────────────
async function extractAndSend(
  node: SceneNode,
  exportFormat: 'PNG' | 'SVG' | 'JPEG' = 'PNG',
  exportScale: number = 2,
): Promise<any> {
  // ── Screenshot / export ───────────────────────────────────────────────────
  let base64Image = '';
  let exportedSvg = '';
  try {
    if (exportFormat === 'SVG' || node.type === 'VECTOR' || node.type === 'BOOLEAN_OPERATION') {
      const svgBytes = await node.exportAsync({ format: 'SVG' });
      exportedSvg = String.fromCharCode(...(svgBytes as Uint8Array));
    }
    const pngBytes = await node.exportAsync({
      format: 'PNG',
      constraint: { type: 'SCALE', value: exportScale },
    });
    base64Image = figma.base64Encode(pngBytes);
  } catch (_) {}

  // ── Metadata tree ─────────────────────────────────────────────────────────
  const metadata = JSON.stringify(extractNode(node));

  // ── CSS (Dev Mode) ────────────────────────────────────────────────────────
  const cssProperties = await (node as any).getCSSAsync?.() ?? {};

  // ── Variants ──────────────────────────────────────────────────────────────
  let variants: any[] = [];
  let componentPropertyDefinitions: Record<string, any> = {};
  if (node.type === 'COMPONENT_SET') {
    variants = extractVariants(node as ComponentSetNode);
    componentPropertyDefinitions = extractComponentProps(node);
  } else if (node.type === 'COMPONENT') {
    const parent = node.parent;
    if (parent?.type === 'COMPONENT_SET') {
      variants = extractVariants(parent as ComponentSetNode);
    }
    componentPropertyDefinitions = extractComponentProps(node);
  } else if (node.type === 'INSTANCE') {
    componentPropertyDefinitions = extractInstanceProps(node);
  }

  // ── Design variables (tokens) ─────────────────────────────────────────────
  const variables: any[] = [];
  try {
    const localVars = await figma.variables.getLocalVariablesAsync();
    for (const v of localVars) variables.push(resolveVariable(v));
  } catch (_) {}

  // ── Named styles ──────────────────────────────────────────────────────────
  const namedStyles: any = {};
  try {
    const [textStyles, colorStyles, effectStyles] = await Promise.all([
      figma.getLocalTextStylesAsync(),
      figma.getLocalPaintStylesAsync(),
      figma.getLocalEffectStylesAsync(),
    ]);
    namedStyles.text = textStyles.map(s => ({
      id: s.id, name: s.name, description: s.description,
      fontName: s.fontName, fontSize: s.fontSize,
      lineHeight: s.lineHeight, letterSpacing: s.letterSpacing,
      textDecoration: s.textDecoration, textCase: s.textCase,
    }));
    namedStyles.colors = colorStyles.map(s => ({
      id: s.id, name: s.name, description: s.description,
      paints: s.paints,
    }));
    namedStyles.effects = effectStyles.map(s => ({
      id: s.id, name: s.name, description: s.description,
      effects: s.effects,
    }));
  } catch (_) {}

  // ── Annotations ───────────────────────────────────────────────────────────
  const annotations = extractAnnotations(node);

  // ── Variable collections (modes/themes) ───────────────────────────────────
  const variableCollections: any[] = [];
  try {
    const cols = await figma.variables.getLocalVariableCollectionsAsync();
    for (const col of cols) {
      variableCollections.push({
        id: col.id,
        name: col.name,
        modes: col.modes,
        defaultModeId: col.defaultModeId,
      });
    }
  } catch (_) {}

  return {
    nodeId:   node.id,
    nodeName: node.name,
    nodeType: node.type,
    fileKey:  figma.fileKey ?? 'unknown',
    pageId:   figma.currentPage.id,
    pageName: figma.currentPage.name,
    description: (node as any).description ?? '',

    // Design data
    metadata,
    // Normalized design context is additive; the raw metadata above remains
    // available to the existing generator and CSS builder.
    designContext: serializeNode(node, 6, true),
    cssProperties,
    base64Image,
    exportedSvg,

    // Component system
    variants,
    componentPropertyDefinitions,
    annotations,

    // Token system
    variables,
    variableCollections,
    namedStyles,
  };
}

// ─────────────────────────────────────────────────────────────────────────────
// Page tree (for Browse tab)
// ─────────────────────────────────────────────────────────────────────────────
function buildPageTree(nodes: readonly SceneNode[], depth = 0): any[] {
  return nodes.map(n => {
    const item: any = {
      id: n.id, name: n.name, type: n.type,
      width: (n as any).width ?? 0,
      height: (n as any).height ?? 0,
      description: (n as any).description ?? '',
    };
    if (depth < 2 && 'children' in n && n.children?.length) {
      item.children = buildPageTree(n.children as readonly SceneNode[], depth + 1);
    }
    return item;
  });
}

// ─────────────────────────────────────────────────────────────────────────────
// Selection change → live UI update
// ─────────────────────────────────────────────────────────────────────────────
/** Lightweight tree for the Selection tab preview — id/name/type/size only, depth 3 */
function previewTree(node: any, depth = 0): any {
  const item: any = {
    id: node.id,
    name: node.name,
    type: node.type,
    width:  Math.round(node.width  ?? 0),
    height: Math.round(node.height ?? 0),
  };
  if (depth < 3 && Array.isArray(node.children) && node.children.length > 0) {
    item.children = node.children.map((c: any) => previewTree(c, depth + 1));
  }
  return item;
}

figma.on('selectionchange', () => {
  const sel = figma.currentPage.selection;
  if (sel.length === 0) {
    figma.ui.postMessage({ type: 'selection-changed', count: 0, label: 'Nothing selected', nodes: [] });
    return;
  }
  figma.ui.postMessage({
    type: 'selection-changed',
    count: sel.length,
    label: sel.length === 1 ? sel[0].name : `${sel.length} nodes selected`,
    nodes: sel.map(n => ({
      id: n.id,
      name: n.name,
      type: n.type,
      width:  Math.round((n as any).width  ?? 0),
      height: Math.round((n as any).height ?? 0),
      hasVariants: n.type === 'COMPONENT_SET' || n.type === 'COMPONENT' || n.type === 'INSTANCE',
      variantCount: n.type === 'COMPONENT_SET' ? (n as ComponentSetNode).children.length : 0,
      children: sel.length === 1 ? previewTree(n).children ?? [] : [],
    })),
  });
});

// ─────────────────────────────────────────────────────────────────────────────
// Message handler
// ─────────────────────────────────────────────────────────────────────────────
figma.ui.onmessage = async (msg) => {

  // ── MCP protocol request (metadata/context/styles/variables/screenshots) ───
  if (msg.type === 'protocol-request') {
    const request = msg.request as ProtocolRequest;
    try {
      const response = await handleProtocolRequest(request);
      figma.ui.postMessage({
        type: 'protocol-response',
        requestId: request.requestId,
        ...response,
      });
    } catch (err: any) {
      figma.ui.postMessage({
        type: 'protocol-response',
        requestId: request.requestId,
        error: err?.message ?? String(err),
      });
    }
    return;
  }

  // ── Extract current selection (multi-select) ──────────────────────────────
  if (msg.type === 'extract-selection') {
    const selection = figma.currentPage.selection;
    if (selection.length === 0) {
      figma.ui.postMessage({ type: 'error', message: 'Nothing selected — select a frame or component first.' });
      return;
    }
    const results: any[] = [];
    let i = 0;
    for (const node of selection) {
      i++;
      figma.ui.postMessage({ type: 'progress', current: i, total: selection.length, name: node.name });
      try {
        const data = await extractAndSend(node, msg.format ?? 'PNG', msg.scale ?? 2);
        results.push(data);
      } catch (err: any) {
        figma.ui.postMessage({ type: 'error', message: `${node.name}: ${err.message}` });
      }
    }
    figma.ui.postMessage({ type: 'extracted-batch', data: results });
  }

  // ── Extract by node ID (Browse tab click) ─────────────────────────────────
  if (msg.type === 'extract-node-id') {
    const node = figma.getNodeById(msg.nodeId) as SceneNode | null;
    if (!node) { figma.ui.postMessage({ type: 'error', message: `Node not found: ${msg.nodeId}` }); return; }
    figma.ui.postMessage({ type: 'progress', current: 1, total: 1, name: node.name });
    try {
      const data = await extractAndSend(node, msg.format ?? 'PNG', msg.scale ?? 2);
      figma.ui.postMessage({ type: 'extracted', data });
    } catch (err: any) {
      figma.ui.postMessage({ type: 'error', message: err.message });
    }
  }

  // ── Load page tree ────────────────────────────────────────────────────────
  if (msg.type === 'load-page-tree') {
    const pageId = msg.pageId;
    let page = figma.currentPage;
    if (pageId) {
      const found = figma.root.children.find((p: PageNode) => p.id === pageId);
      if (found) page = found;
    }
    figma.ui.postMessage({
      type: 'page-tree',
      data: buildPageTree(page.children),
      pageId: page.id,
      pageName: page.name,
    });
  }

  // ── Load page list ────────────────────────────────────────────────────────
  if (msg.type === 'load-page-list') {
    figma.ui.postMessage({
      type: 'page-list',
      pages: figma.root.children.map((p: PageNode) => ({ id: p.id, name: p.name })),
      currentPageId: figma.currentPage.id,
    });
  }

  // ── Navigate to / zoom on a node ─────────────────────────────────────────
  if (msg.type === 'focus-node') {
    try {
      const node = figma.getNodeById(msg.nodeId) as SceneNode | null;
      if (node) {
        figma.currentPage.selection = [node];
        figma.viewport.scrollAndZoomIntoView([node]);
      }
    } catch (_) {}
  }

  // ── Switch to a different page ────────────────────────────────────────────
  if (msg.type === 'switch-page') {
    try {
      const page = figma.root.children.find((p: PageNode) => p.id === msg.pageId);
      if (page) {
        await figma.setCurrentPageAsync(page);
        figma.ui.postMessage({
          type: 'page-tree',
          data: buildPageTree(page.children),
          pageId: page.id,
          pageName: page.name,
        });
      }
    } catch (_) {}
  }

};
