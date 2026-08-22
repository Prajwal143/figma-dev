/// <reference types="@figma/plugin-typings" />

type SerializedStyle = {
  fontFamily?: string;
  fontWeight?: string;
  fontStyle?: string;
  fontSize?: number | string;
  lineHeight?: string;
  letterSpacing?: string;
  textCase?: string;
  textDecoration?: string;
  textAlignHorizontal?: string;
  textAlignVertical?: string;
};

type SerializedNode = {
  id: string;
  name: string;
  type: string;
  visible?: boolean;
  bounds?: { x: number; y: number; width: number; height: number };
  rotation?: number;
  opacity?: number;
  blendMode?: string;
  characters?: string;
  textStyle?: SerializedStyle;
  textSegments?: Array<{
    characters: string;
    style: SerializedStyle;
    fills?: Array<Record<string, unknown>>;
  }>;
  styles?: Record<string, unknown>;
  layout?: Record<string, unknown>;
  constraints?: Record<string, string>;
  effects?: Array<{ type: string; css?: string }>;
  componentId?: string;
  componentName?: string;
  componentProperties?: Record<string, { value: string; type: string }>;
  boundVariables?: Record<string, string>;
  children?: SerializedNode[];
  childCount?: number;
};

const isMixed = (value: unknown): value is symbol => typeof value === "symbol";

const clampColor = (value: number): number =>
  Math.min(255, Math.max(0, Math.round(value * 255)));

const toHex = (color: any): string => {
  const values = [color?.r ?? 0, color?.g ?? 0, color?.b ?? 0].map(clampColor);
  return `#${values.map((value) => value.toString(16).padStart(2, "0")).join("")}`;
};

const toRgba = (color: any, opacity?: number): string => {
  const r = clampColor(color?.r ?? 0);
  const g = clampColor(color?.g ?? 0);
  const b = clampColor(color?.b ?? 0);
  const alpha = Math.round((opacity ?? 1) * (color?.a ?? 1) * 100) / 100;
  return alpha === 1 ? toHex(color) : `rgba(${r}, ${g}, ${b}, ${alpha})`;
};

const fontWeight = (style: string): string => {
  const value = style.toLowerCase();
  if (value.includes("thin") || value.includes("hairline")) return "100";
  if (value.includes("extralight") || value.includes("ultra light") || value.includes("extra light")) return "200";
  if (value.includes("light")) return "300";
  if (value.includes("regular") || value.includes("normal") || value === "roman") return "400";
  if (value.includes("medium")) return "500";
  if (value.includes("semibold") || value.includes("semi bold") || value.includes("demibold") || value.includes("demi bold")) return "600";
  if (value.includes("extrabold") || value.includes("extra bold") || value.includes("ultra bold")) return "800";
  if (value.includes("bold")) return "700";
  if (value.includes("black") || value.includes("heavy")) return "900";
  return "400";
};

const fontStyle = (style: string): string | undefined => {
  const value = style.toLowerCase();
  if (value.includes("italic")) return "italic";
  if (value.includes("oblique")) return "oblique";
  return undefined;
};

const serializePaint = (paint: any): Record<string, unknown> | null => {
  if (!paint || paint.visible === false) return null;

  if (paint.type === "SOLID" && paint.color) {
    const result: Record<string, unknown> = {
      type: "SOLID",
      color: toRgba(paint.color, paint.opacity),
      opacity: paint.opacity,
    };
    const variable = paint.boundVariables?.color;
    if (variable?.id) result.variableId = variable.id;
    return result;
  }

  if (paint.type === "IMAGE") {
    return {
      type: "IMAGE",
      imageRef: paint.imageHash ?? undefined,
      scaleMode: paint.scaleMode,
      opacity: paint.opacity,
    };
  }

  if (paint.type?.startsWith("GRADIENT_") && Array.isArray(paint.gradientStops)) {
    return {
      type: paint.type,
      opacity: paint.opacity,
      gradientStops: paint.gradientStops.map((stop: any) => ({
        color: toRgba(stop.color),
        position: Math.round(stop.position * 100) / 100,
      })),
    };
  }

  return { type: paint.type, opacity: paint.opacity };
};

const serializePaints = (paints: unknown): Array<Record<string, unknown>> => {
  if (isMixed(paints) || !Array.isArray(paints)) return [];
  return paints
    .map(serializePaint)
    .filter((paint): paint is Record<string, unknown> => paint !== null);
};

const serializeTextStyle = (node: any): SerializedStyle => {
  const style: SerializedStyle = {};
  const name = node.fontName;

  if (isMixed(name)) {
    style.fontFamily = "mixed";
    style.fontWeight = "mixed";
  } else if (name) {
    style.fontFamily = name.family;
    style.fontWeight = fontWeight(name.style);
    style.fontStyle = fontStyle(name.style);
  }

  style.fontSize = isMixed(node.fontSize) ? "mixed" : node.fontSize;

  if (!isMixed(node.lineHeight)) {
    const lineHeight = node.lineHeight;
    if (lineHeight?.unit === "PIXELS") style.lineHeight = `${lineHeight.value}px`;
    if (lineHeight?.unit === "PERCENT") style.lineHeight = `${Math.round(lineHeight.value)}%`;
  }

  if (!isMixed(node.letterSpacing)) {
    const letterSpacing = node.letterSpacing;
    if (letterSpacing?.unit === "PIXELS" && letterSpacing.value !== 0) style.letterSpacing = `${letterSpacing.value}px`;
    if (letterSpacing?.unit === "PERCENT" && letterSpacing.value !== 0) style.letterSpacing = `${letterSpacing.value}%`;
  }

  if (!isMixed(node.textCase) && node.textCase !== "ORIGINAL") {
    style.textCase = ({
      UPPER: "uppercase",
      LOWER: "lowercase",
      TITLE: "capitalize",
      SMALL_CAPS: "small-caps",
      SMALL_CAPS_FORCED: "small-caps",
    } as Record<string, string>)[node.textCase] ?? node.textCase;
  }

  if (!isMixed(node.textDecoration) && node.textDecoration !== "NONE") {
    style.textDecoration = node.textDecoration === "UNDERLINE" ? "underline" : "line-through";
  }

  style.textAlignHorizontal = isMixed(node.textAlignHorizontal) ? "mixed" : node.textAlignHorizontal;
  style.textAlignVertical = isMixed(node.textAlignVertical) ? "mixed" : node.textAlignVertical;
  return style;
};

const sameFont = (left: any, right: any): boolean =>
  left?.family === right?.family && left?.style === right?.style;

const samePaints = (left: unknown, right: unknown): boolean =>
  JSON.stringify(serializePaints(left)) === JSON.stringify(serializePaints(right));

const serializeTextSegments = (node: any): SerializedNode["textSegments"] => {
  const mixed = [
    node.fontName,
    node.fontSize,
    node.fills,
    node.letterSpacing,
    node.lineHeight,
    node.textDecoration,
    node.textCase,
  ].some(isMixed);
  if (!mixed || !node.characters) return undefined;

  try {
    const segments: NonNullable<SerializedNode["textSegments"]> = [];
    let start = 0;
    while (start < node.characters.length) {
      const firstFont = node.getRangeFontName(start, start + 1);
      const firstSize = node.getRangeFontSize(start, start + 1);
      const firstFills = node.getRangeFills(start, start + 1);
      let end = start + 1;

      while (end < node.characters.length) {
        const currentFont = node.getRangeFontName(end, end + 1);
        const currentSize = node.getRangeFontSize(end, end + 1);
        const currentFills = node.getRangeFills(end, end + 1);
        if (
          isMixed(currentFont) ||
          isMixed(currentSize) ||
          !sameFont(firstFont, currentFont) ||
          currentSize !== firstSize ||
          !samePaints(firstFills, currentFills)
        ) break;
        end++;
      }

      const style: SerializedStyle = {
        fontFamily: firstFont.family,
        fontWeight: fontWeight(firstFont.style),
        fontSize: firstSize,
      };
      const styleName = fontStyle(firstFont.style);
      if (styleName) style.fontStyle = styleName;

      const lineHeight = node.getRangeLineHeight(start, start + 1);
      if (!isMixed(lineHeight)) {
        if (lineHeight?.unit === "PIXELS") style.lineHeight = `${lineHeight.value}px`;
        if (lineHeight?.unit === "PERCENT") style.lineHeight = `${Math.round(lineHeight.value)}%`;
      }

      const letterSpacing = node.getRangeLetterSpacing(start, start + 1);
      if (!isMixed(letterSpacing)) {
        if (letterSpacing?.unit === "PIXELS" && letterSpacing.value !== 0) style.letterSpacing = `${letterSpacing.value}px`;
        if (letterSpacing?.unit === "PERCENT" && letterSpacing.value !== 0) style.letterSpacing = `${letterSpacing.value}%`;
      }

      const fills = serializePaints(firstFills);
      const segment: NonNullable<SerializedNode["textSegments"]>[number] = {
        characters: node.characters.slice(start, end),
        style,
      };
      if (fills.length > 0) segment.fills = fills;
      segments.push(segment);
      start = end;
    }
    return segments.length > 0 ? segments : undefined;
  } catch (_) {
    return undefined;
  }
};

const serializeLayout = (node: any): Record<string, unknown> | undefined => {
  if (node.layoutMode === undefined) return undefined;
  const layout: Record<string, unknown> = {
    mode: node.layoutMode === "HORIZONTAL" ? "row" : node.layoutMode === "VERTICAL" ? "column" : "none",
  };

  if (node.layoutMode !== "NONE") {
    layout.justifyContent = ({ MIN: "flex-start", MAX: "flex-end", CENTER: "center", SPACE_BETWEEN: "space-between" } as Record<string, string>)[node.primaryAxisAlignItems] ?? "flex-start";
    layout.alignItems = ({ MIN: "flex-start", MAX: "flex-end", CENTER: "center", BASELINE: "baseline" } as Record<string, string>)[node.counterAxisAlignItems] ?? "flex-start";
    if (node.itemSpacing > 0) layout.gap = `${node.itemSpacing}px`;
    if (node.layoutWrap === "WRAP") layout.wrap = true;
  }

  const top = node.paddingTop ?? 0;
  const right = node.paddingRight ?? 0;
  const bottom = node.paddingBottom ?? 0;
  const left = node.paddingLeft ?? 0;
  if (top || right || bottom || left) {
    layout.padding = top === right && right === bottom && bottom === left
      ? `${top}px`
      : top === bottom && left === right
        ? `${top}px ${right}px`
        : `${top}px ${right}px ${bottom}px ${left}px`;
  }

  const sizing: Record<string, string> = {};
  if (node.layoutSizingHorizontal) sizing.horizontal = String(node.layoutSizingHorizontal).toLowerCase().replace("fixed", "fixed").replace("fill", "fill").replace("hug", "hug");
  if (node.layoutSizingVertical) sizing.vertical = String(node.layoutSizingVertical).toLowerCase().replace("fixed", "fixed").replace("fill", "fill").replace("hug", "hug");
  if (Object.keys(sizing).length > 0) layout.sizing = sizing;
  if (node.layoutPositioning === "ABSOLUTE") layout.position = "absolute";
  return layout;
};

const serializeEffects = (node: any): Array<{ type: string; css?: string }> => {
  if (!Array.isArray(node.effects)) return [];
  return node.effects.filter((effect: any) => effect.visible !== false).map((effect: any) => {
    const result: { type: string; css?: string } = { type: effect.type };
    if (effect.type === "DROP_SHADOW" || effect.type === "INNER_SHADOW") {
      const inset = effect.type === "INNER_SHADOW" ? "inset " : "";
      result.css = `${inset}${effect.offset?.x ?? 0}px ${effect.offset?.y ?? 0}px ${effect.radius ?? 0}px ${effect.spread ?? 0}px ${toRgba(effect.color)}`;
    } else if (effect.type === "LAYER_BLUR" || effect.type === "BACKGROUND_BLUR") {
      result.css = `blur(${effect.radius ?? 0}px)`;
    }
    return result;
  });
};

const serializeBoundVariables = (node: any): Record<string, string> | undefined => {
  if (!node.boundVariables || typeof node.boundVariables !== "object") return undefined;
  const result: Record<string, string> = {};
  for (const [key, binding] of Object.entries(node.boundVariables)) {
    if (binding && typeof binding === "object" && "id" in (binding as any)) {
      result[key] = String((binding as any).id);
    } else if (Array.isArray(binding)) {
      binding.forEach((item: any, index: number) => {
        if (item?.id) result[`${key}[${index}]`] = String(item.id);
      });
    }
  }
  return Object.keys(result).length > 0 ? result : undefined;
};

const serializeStyles = (node: any): Record<string, unknown> => {
  const styles: Record<string, unknown> = {};
  if (node.fills !== undefined) styles.fills = serializePaints(node.fills);
  if (node.strokes !== undefined) styles.strokes = serializePaints(node.strokes);
  if (typeof node.strokeWeight === "number" && node.strokeWeight > 0) styles.strokeWeight = `${node.strokeWeight}px`;
  if (node.strokeAlign) styles.strokeAlign = node.strokeAlign;
  if (node.cornerRadius !== undefined && !isMixed(node.cornerRadius) && node.cornerRadius > 0) styles.borderRadius = `${node.cornerRadius}px`;
  if (isMixed(node.cornerRadius) && node.topLeftRadius !== undefined) {
    styles.borderRadius = `${node.topLeftRadius}px ${node.topRightRadius}px ${node.bottomRightRadius}px ${node.bottomLeftRadius}px`;
  }
  if (node.clipsContent) styles.overflow = "hidden";
  return styles;
};

const serializeConstraints = (node: any): Record<string, string> | undefined => {
  const constraints = node.constraints;
  if (!constraints || (constraints.horizontal === "MIN" && constraints.vertical === "MIN")) return undefined;
  return { horizontal: constraints.horizontal, vertical: constraints.vertical };
};

const serializeComponentProperties = (node: any): Record<string, { value: string; type: string }> | undefined => {
  const properties = node.componentProperties;
  if (!properties || typeof properties !== "object") return undefined;
  return Object.entries(properties).reduce<Record<string, { value: string; type: string }>>(
    (result, [key, value]: [string, any]) => {
      result[key] = {
        value: String(value?.value ?? ""),
        type: String(value?.type ?? ""),
      };
      return result;
    },
    {},
  );
};

function serializeNode(
  node: any,
  maxDepth = 6,
  includeInvisible = false,
  currentDepth = 0,
): SerializedNode | null {
  if (!node || node.type === "DOCUMENT") return null;
  if (!includeInvisible && node.visible === false) return null;

  const result: SerializedNode = {
    id: node.id,
    name: node.name,
    type: node.type,
  };

  if (node.visible === false) result.visible = false;
  if (typeof node.x === "number" && typeof node.y === "number" && typeof node.width === "number" && typeof node.height === "number") {
    result.bounds = {
      x: Math.round(node.x * 100) / 100,
      y: Math.round(node.y * 100) / 100,
      width: Math.round(node.width * 100) / 100,
      height: Math.round(node.height * 100) / 100,
    };
  }
  if (typeof node.rotation === "number" && node.rotation !== 0) result.rotation = node.rotation;
  if (typeof node.opacity === "number" && node.opacity < 1) result.opacity = node.opacity;
  if (node.blendMode && node.blendMode !== "PASS_THROUGH" && node.blendMode !== "NORMAL") result.blendMode = node.blendMode;

  const styles = serializeStyles(node);
  if (Object.keys(styles).length > 0) result.styles = styles;
  const layout = serializeLayout(node);
  if (layout) result.layout = layout;
  const effects = serializeEffects(node);
  if (effects.length > 0) result.effects = effects;
  const constraints = serializeConstraints(node);
  if (constraints) result.constraints = constraints;
  const boundVariables = serializeBoundVariables(node);
  if (boundVariables) result.boundVariables = boundVariables;

  if (node.type === "TEXT") {
    result.characters = node.characters;
    result.textStyle = serializeTextStyle(node);
    result.textSegments = serializeTextSegments(node);
  }

  if (node.type === "COMPONENT" || node.type === "INSTANCE") {
    result.componentId = node.id;
    result.componentName = node.name;
    result.componentProperties = serializeComponentProperties(node);
  }

  if (Array.isArray(node.children)) {
    if (currentDepth < maxDepth) {
      result.children = node.children
        .map((child: any) => serializeNode(child, maxDepth, includeInvisible, currentDepth + 1))
        .filter((child: SerializedNode | null): child is SerializedNode => child !== null);
    } else {
      result.childCount = node.children.filter((child: any) => includeInvisible || child.visible !== false).length;
    }
  }

  return result;
}
