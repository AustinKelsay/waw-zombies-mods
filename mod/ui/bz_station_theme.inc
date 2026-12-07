#ifndef BZ_STATION_THEME_INC
#define BZ_STATION_THEME_INC

// Shared Station plate for default-aligned 640x480, fullscreen 0 menus.
// Include after ui/menudef.h. Use BZ_ST_FRAME, BZ_ST_HEADER_RAIL,
// BZ_ST_HEADER_TITLE and BZ_ST_SECTION with the Station's enamel pair.
// BZ_ST_CONTEXT, BZ_ST_POINTS, BZ_ST_FOOTER and BZ_ST_CLOSE_BUTTON style
// literal itemDefs. Bind points to ui_bz_score and feedback to ui_bz_feedback.
// Reuse BZ_ST_ICON, BZ_ST_EFFECT and BZ_ST_WRAPPED_EFFECT for linked art and copy.
//
// Macro rects need explicit alignment because their directives share a source line.
// Draw the BZ_ST_ROW_* variants before the button, icon and effects.
// Each draws the same body and right-aligned status lane when its state matches.
// Pass the existing display dvar and a separate per-client integer state dvar.
// Use the GSC sync point to derive both from the same decision. BZ_ST_ROW_LOCKED
// takes the real reason as literal text or BZ_ST_LIVE(displayDvar).
// The lane's horizontal inset is measured from the right edge (e.g. -7).
//
// Keep each button's name, numeric rect, type and response literal for menu_rects.
// BZ_ST_ROW_BUTTON paints the named ready layer on focus and restores it on blur.
// Set the menu focuscolor to BZ_ST_INK, and call BZ_ST_RESET_FOCUS in onOpen.
// Keep the literal Close response in both onEsc and the Close item action.

#define BZ_ST_PLATE          0.125 0.122 0.106 0.97
#define BZ_ST_RAIL           0.188 0.176 0.145 1
#define BZ_ST_ROW            0.200 0.192 0.157 1
#define BZ_ST_RULE           0.345 0.322 0.263 1
#define BZ_ST_RIM            0.482 0.439 0.345 1
#define BZ_ST_INK            0.949 0.922 0.859 1
#define BZ_ST_SECONDARY      0.788 0.753 0.675 1
#define BZ_ST_BRASS          0.851 0.741 0.510 1
#define BZ_ST_GOLD           0.953 0.722 0.212 1
#define BZ_ST_FOCUS_FILL     0.278 0.231 0.149 1
#define BZ_ST_FOCUS_EDGE     0.651 0.510 0.282 1
#define BZ_ST_SHORT_INK      0.925 0.671 0.565 1
#define BZ_ST_LOCKED_INK     0.725 0.686 0.612 1
#define BZ_ST_LOCKED_FILL    0.145 0.141 0.122 1
#define BZ_ST_LOCKED_EDGE    0.271 0.259 0.224 1
#define BZ_ST_SET_FILL       0.200 0.220 0.165 1
#define BZ_ST_SET_EDGE       0.408 0.447 0.318 1
#define BZ_ST_SET_INK        0.741 0.784 0.596 1
#define BZ_ST_BALANCE        0.129 0.118 0.090 1
#define BZ_ST_CLOSE_FILL     0.208 0.169 0.137 1
#define BZ_ST_CLOSE_EDGE     0.522 0.424 0.333 1

#define BZ_ST_PERKS_ENAMEL   0.573 0.698 0.541 1
#define BZ_ST_PERKS_TINT     0.188 0.227 0.173 1
#define BZ_ST_CLASS_ENAMEL   0.620 0.686 0.737 1
#define BZ_ST_CLASS_TINT     0.173 0.204 0.220 1
// Squad Station (the former Arsenal & Squad Station, ADR-0010): olive drab field enamel.
#define BZ_ST_SQUAD_ENAMEL   0.690 0.667 0.427 1
#define BZ_ST_SQUAD_TINT     0.212 0.204 0.129 1
#define BZ_ST_PAP_ENAMEL     0.729 0.612 0.741 1
#define BZ_ST_PAP_TINT       0.235 0.188 0.243 1

#define BZ_ST_TITLE_FONT     UI_FONT_OBJECTIVE
#define BZ_ST_NAME_FONT      UI_FONT_BOLD
#define BZ_ST_BODY_FONT      UI_FONT_NORMAL
#define BZ_ST_TITLE_SCALE    0.56
#define BZ_ST_NAME_SCALE     0.36
#define BZ_ST_BODY_SCALE     0.32
#define BZ_ST_STATUS_SCALE   0.34

// Numeric presentation states. Keep these in sync with the GSC UI producers.
#define BZ_ST_LOCKED     0
#define BZ_ST_AVAILABLE  1
#define BZ_ST_SHORT      2
#define BZ_ST_OWNED      3
#define BZ_ST_EQUIPPED   4
#define BZ_ST_MAXED      5

#define BZ_ST_FRAME(bounds) \
    itemDef { rect bounds HORIZONTAL_ALIGN_DEFAULT VERTICAL_ALIGN_DEFAULT style WINDOW_STYLE_FILLED backcolor BZ_ST_PLATE \
              border WINDOW_BORDER_FULL bordersize 1 bordercolor BZ_ST_RIM visible 1 decoration }

#define BZ_ST_HEADER_RAIL(bounds) \
    itemDef { rect bounds HORIZONTAL_ALIGN_DEFAULT VERTICAL_ALIGN_DEFAULT style WINDOW_STYLE_FILLED backcolor BZ_ST_RAIL \
              border WINDOW_BORDER_HORZ bordersize 1 bordercolor BZ_ST_RULE visible 1 decoration }

#define BZ_ST_HEADER_TITLE(bounds, caption, enamel, tint) \
    itemDef { rect bounds HORIZONTAL_ALIGN_DEFAULT VERTICAL_ALIGN_DEFAULT text caption style WINDOW_STYLE_FILLED backcolor tint \
              border WINDOW_BORDER_VERT bordersize 2 bordercolor enamel visible 1 decoration \
              BZ_ST_TEXT(BZ_ST_TITLE_FONT, BZ_ST_TITLE_SCALE, ITEM_ALIGN_MIDDLE_LEFT, 9, 0, BZ_ST_INK) }

#define BZ_ST_SECTION(bounds, caption, enamel) \
    itemDef { rect bounds HORIZONTAL_ALIGN_DEFAULT VERTICAL_ALIGN_DEFAULT text caption style WINDOW_STYLE_FILLED backcolor BZ_ST_RAIL \
              border WINDOW_BORDER_HORZ bordersize 1 bordercolor BZ_ST_RULE visible 1 decoration \
              BZ_ST_TEXT(BZ_ST_NAME_FONT, BZ_ST_BODY_SCALE, ITEM_ALIGN_MIDDLE_LEFT, 6, 0, enamel) }

#define BZ_ST_LIVE(valueDvar) exp text( dvarString( valueDvar ) );

#define BZ_ST_CONTEXT \
    type ITEM_TYPE_TEXT visible 1 decoration \
    BZ_ST_TEXT(BZ_ST_NAME_FONT, BZ_ST_BODY_SCALE, ITEM_ALIGN_MIDDLE_RIGHT, 0, 0, BZ_ST_SECONDARY)

#define BZ_ST_POINTS \
    type ITEM_TYPE_TEXT style WINDOW_STYLE_FILLED backcolor BZ_ST_BALANCE \
    border WINDOW_BORDER_FULL bordersize 1 bordercolor BZ_ST_RULE visible 1 decoration \
    BZ_ST_TEXT(BZ_ST_NAME_FONT, BZ_ST_NAME_SCALE, ITEM_ALIGN_MIDDLE_RIGHT, -6, 0, BZ_ST_BRASS)

#define BZ_ST_FOOTER \
    type ITEM_TYPE_TEXT style WINDOW_STYLE_FILLED backcolor BZ_ST_RAIL \
    border WINDOW_BORDER_HORZ bordersize 1 bordercolor BZ_ST_RULE visible 1 decoration \
    BZ_ST_TEXT(BZ_ST_BODY_FONT, BZ_ST_BODY_SCALE, ITEM_ALIGN_MIDDLE_LEFT, 7, 0, BZ_ST_SECONDARY)

#define BZ_ST_CLOSE_BUTTON \
    style WINDOW_STYLE_FILLED backcolor BZ_ST_CLOSE_FILL \
    border WINDOW_BORDER_FULL bordersize 1 bordercolor BZ_ST_CLOSE_EDGE visible 1 \
    text "CLOSE [ESC]" \
    BZ_ST_TEXT(BZ_ST_NAME_FONT, BZ_ST_BODY_SCALE, ITEM_ALIGN_MIDDLE_CENTER, 0, 0, BZ_ST_INK) \
    mouseEnter { play "mouse_over"; }

#define BZ_ST_ICON(bounds, materialName) \
    itemDef { rect bounds HORIZONTAL_ALIGN_DEFAULT VERTICAL_ALIGN_DEFAULT style WINDOW_STYLE_SHADER background materialName \
              forecolor 1 1 1 1 visible 1 decoration }

#define BZ_ST_EFFECT(bounds, caption, baseline) \
    BZ_ST_EFFECT_ITEM(bounds, caption, baseline, decoration)

#define BZ_ST_WRAPPED_EFFECT(bounds, caption, baseline) \
    BZ_ST_EFFECT_ITEM(bounds, caption, baseline, decoration autowrapped)

#define BZ_ST_EFFECT_ITEM(bounds, caption, baseline, extra) \
    itemDef { type ITEM_TYPE_TEXT rect bounds HORIZONTAL_ALIGN_DEFAULT VERTICAL_ALIGN_DEFAULT text caption visible 1 extra \
              BZ_ST_TEXT(BZ_ST_BODY_FONT, BZ_ST_BODY_SCALE, ITEM_ALIGN_LEFT, 0, baseline, BZ_ST_SECONDARY) }

#define BZ_ST_ROW_AVAILABLE(itemName, bounds, inset, baseline, displayDvar, stateDvar) \
    BZ_ST_ROW_STATE(itemName, group "bz_station_ready", bounds, inset, baseline, BZ_ST_LIVE(displayDvar), \
                    stateDvar, BZ_ST_AVAILABLE, BZ_ST_ROW, BZ_ST_RULE, BZ_ST_BRASS)

#define BZ_ST_ROW_SHORT(bounds, inset, baseline, displayDvar, stateDvar) \
    BZ_ST_ROW_STATE("", group "bz_station_inactive", bounds, inset, baseline, BZ_ST_LIVE(displayDvar), \
                    stateDvar, BZ_ST_SHORT, BZ_ST_ROW, BZ_ST_RULE, BZ_ST_SHORT_INK)

#define BZ_ST_ROW_LOCKED(bounds, inset, baseline, reason, stateDvar) \
    BZ_ST_ROW_STATE("", group "bz_station_inactive", bounds, inset, baseline, reason, \
                    stateDvar, BZ_ST_LOCKED, BZ_ST_LOCKED_FILL, BZ_ST_LOCKED_EDGE, BZ_ST_LOCKED_INK)

#define BZ_ST_ROW_OWNED(bounds, inset, baseline, displayDvar, stateDvar) \
    BZ_ST_ROW_SET(bounds, inset, baseline, displayDvar, stateDvar, BZ_ST_OWNED)

#define BZ_ST_ROW_EQUIPPED(bounds, inset, baseline, displayDvar, stateDvar) \
    BZ_ST_ROW_SET(bounds, inset, baseline, displayDvar, stateDvar, BZ_ST_EQUIPPED)

#define BZ_ST_ROW_MAXED(bounds, inset, baseline, displayDvar, stateDvar) \
    BZ_ST_ROW_SET(bounds, inset, baseline, displayDvar, stateDvar, BZ_ST_MAXED)

#define BZ_ST_ROW_BUTTON(readyItem, caption, inset, baseline) \
    BZ_ST_TEXT(BZ_ST_NAME_FONT, BZ_ST_NAME_SCALE, ITEM_ALIGN_LEFT, inset, baseline, BZ_ST_INK) \
    text caption style WINDOW_STYLE_EMPTY visible 1 \
    mouseEnter { play "mouse_over"; } \
    onFocus { setitemcolor readyItem backcolor BZ_ST_FOCUS_FILL; \
              setitemcolor readyItem bordercolor BZ_ST_FOCUS_EDGE; \
              setitemcolor readyItem forecolor BZ_ST_GOLD; } \
    leaveFocus { BZ_ST_RESTORE_READY(readyItem) }

#define BZ_ST_RESET_FOCUS BZ_ST_RESTORE_READY("bz_station_ready")

#define BZ_ST_RESTORE_READY(readyItem) \
    setitemcolor readyItem backcolor BZ_ST_ROW; \
    setitemcolor readyItem bordercolor BZ_ST_RULE; \
    setitemcolor readyItem forecolor BZ_ST_BRASS;

#define BZ_ST_ROW_SET(bounds, inset, baseline, displayDvar, stateDvar, stateValue) \
    BZ_ST_ROW_STATE("", group "bz_station_inactive", bounds, inset, baseline, BZ_ST_LIVE(displayDvar), \
                    stateDvar, stateValue, BZ_ST_SET_FILL, BZ_ST_SET_EDGE, BZ_ST_SET_INK)

#define BZ_ST_ROW_STATE(itemName, groupField, bounds, inset, baseline, statusField, stateDvar, stateValue, fill, edge, ink) \
    BZ_ST_ROW_WHEN(itemName, groupField, bounds, inset, baseline, statusField, dvarInt( stateDvar ) == stateValue, fill, edge, ink)

// Alternate visibility predicate for a row behind a client-local feature gate.
#define BZ_ST_ROW_WHEN(itemName, groupField, bounds, inset, baseline, statusField, condition, fill, edge, ink) \
    itemDef { name itemName groupField rect bounds HORIZONTAL_ALIGN_DEFAULT VERTICAL_ALIGN_DEFAULT type ITEM_TYPE_TEXT statusField \
              style WINDOW_STYLE_FILLED backcolor fill \
              border WINDOW_BORDER_HORZ bordersize 1 bordercolor edge decoration \
              visible when( condition ); \
              BZ_ST_TEXT(BZ_ST_NAME_FONT, BZ_ST_STATUS_SCALE, ITEM_ALIGN_RIGHT, inset, baseline, ink) }

#define BZ_ST_TEXT(face, size, align, inset, baseline, ink) \
    textfont face textscale size textstyle ITEM_TEXTSTYLE_SHADOWED \
    textalign align textalignx inset textaligny baseline forecolor ink

#endif
