// Shared Zombie Gauntlet UI macros for Call of Duty: World at War 1.7 menus.
// Included by mod/ui/pc_gamesetup_coop.menu and build-patched stock menus
// (ui/main.menu, ui/levels.menu, ui/xboxlive_lobby.menu, ui/systemlink_lobby.menu).
// Implements ADR-0006 3-Mode Architecture: Classic Mode, Enhanced Mode (single map),
// and unified Zombie Gauntlet (always Enhanced + continuous random Next Maps).

#include "ui/bz_menus.inc"

// Clears all persisted Gauntlet Run state dvars and the transient arrival marker.
// Uses native menu setdvar instead of escaped empty quotes inside exec strings
// (linker_pc.exe strips the backslashes, which breaks UI_RunMenuScript).
#define GAUNTLET_CLEAR_RUN_STATE_EXEC \
	setdvar gauntlet_active "0"; \
	setdvar gauntlet_run_id ""; \
	setdvar gauntlet_pending_transition "0"; \
	setdvar gauntlet_cycle "1"; \
	setdvar gauntlet_stage "1"; \
	setdvar gauntlet_cycle_order ""; \
	setdvar gauntlet_current_map ""; \
	setdvar gauntlet_announced_map ""; \
	setdvar gauntlet_start_round ""; \
	setdvar gauntlet_target_round ""; \
	setdvar gauntlet_total_rounds "0"; \
	setdvar gauntlet_fresh_run "0"; \
	setdvar gauntlet_player_points ""; \
	setdvar gauntlet_player_perks ""; \
	setdvar gauntlet_bz_perm ""; \
	setdvar gauntlet_bz_perks ""; \
	setdvar gauntlet_bz_weapons ""; \
	setdvar gauntlet_bz_gear ""; \
	setdvar gauntlet_bz_companions ""; \
	setdvar gauntlet_next_map ""; \
	setdvar gauntlet_next_display ""; \
	setdvar gauntlet_disconnected_players ""; \
	setdvar gauntlet_spectators ""; \
	setdvar gauntlet_lobby_status ""; \
	setdvar gauntlet_lobby_arrival "idle"; \
	setdvar gauntlet_world_state ""; \
	setdvar gauntlet_roguelite_last ""; \
	setdvar gauntlet_directive_last ""; \
	setdvar gauntlet_boons ""; \
	setdvar gauntlet_bounty_last "";

// Solo entry (Unified Zombie Gauntlet): enables Zombie Gauntlet + all shipped
// Enhanced Mode (Base Zombies) gates, clears stale Run state before the chosen Start Map launches.
#define GAUNTLET_SOLO_START_ACTION \
	setdvar credits "0"; \
	setdvar credits_active "0"; \
	GAUNTLET_CLEAR_RUN_STATE_EXEC \
	setdvar gauntlet_enabled "1"; \
	exec "set onlinegame 0; set systemlink 0; set splitscreen 0; set arcademode 0; set zombiemode 1; set gauntlet_enabled 1; set gauntlet_roguelite 0; set bz_enabled 1; set bz_perks_enabled 1; set bz_classes_enabled 1; set bz_pap_enabled 1; set bz_elements_enabled 1; set bz_companions_enabled 1";

// Solo Gauntlet Roguelite entry: Zombie Gauntlet with per-map Perk Machines instead of the
// Perk Station (gauntlet_roguelite 1 always travels with gauntlet_enabled 1).
#define GAUNTLET_ROGUELITE_SOLO_START_ACTION \
	setdvar credits "0"; \
	setdvar credits_active "0"; \
	GAUNTLET_CLEAR_RUN_STATE_EXEC \
	setdvar gauntlet_enabled "1"; \
	exec "set onlinegame 0; set systemlink 0; set splitscreen 0; set arcademode 0; set zombiemode 1; set gauntlet_enabled 1; set gauntlet_roguelite 1; set bz_enabled 1; set bz_perks_enabled 1; set bz_classes_enabled 1; set bz_pap_enabled 1; set bz_elements_enabled 1; set bz_companions_enabled 1";

// A missing dvar means included. Register it before setting the choice so
// WaW logs even the first exclusion for the Kino launcher.
#define GAUNTLET_POOL_CHOICE( key, x, y, align, condition, label, nextValue, tint ) \
	itemDef \
	{ \
		name key \
		type ITEM_TYPE_BUTTON \
		rect x y 78 22 align VERTICAL_ALIGN_TOP \
		text label \
		textfont UI_FONT_NORMAL \
		textscale TEXTSIZE_SMALL \
		textstyle ITEM_TEXTSTYLE_SHADOWED \
		textalignx 4 textaligny 16 \
		forecolor tint \
		visible when( condition ); \
		mouseEnter { play "mouse_over"; } \
		action { play "mouse_click"; setdvar key "0"; setdvar key nextValue; } \
	}

#define GAUNTLET_POOL_TOGGLE( key, x, y, align, showPool ) \
	GAUNTLET_POOL_CHOICE( key, x, y, align, ( showPool ) && dvarInt( key ) != 1, "Included", "1", BZ_COLOR_ACCENT ) \
	GAUNTLET_POOL_CHOICE( key, x, y, align, ( showPool ) && dvarInt( key ) == 1, "Excluded", "0", 1 0.52 0.40 1 )

// Solo Start Map picker. Each action resets the Run and launches one fixed map.
#define GAUNTLET_START_MAP_BUTTON( itemName, y, label, setup, launch, exclusion, visibility ) \
	itemDef \
	{ \
		name itemName \
		type ITEM_TYPE_BUTTON \
		rect 90 y 285 32 HORIZONTAL_ALIGN_LEFT VERTICAL_ALIGN_TOP \
		text label \
		textfont UI_FONT_NORMAL \
		textscale TEXTSIZE_DEFAULT \
		textstyle ITEM_TEXTSTYLE_SHADOWED \
		textalignx 8 \
		textaligny 22 \
		forecolor COLOR_TEXT \
		visible visibility \
		mouseEnter { play "mouse_over"; } \
		action { play "mouse_click"; setup execNowOnDvarIntValue gauntlet_enabled 1 "set exclusion 0"; setdvar ui_autoContinue "1"; launch } \
	}

#define GAUNTLET_START_HINT "Click a map to start now. Toggle Included or Excluded for later Stages."
#define GAUNTLET_START_MAP_MENU( menuName, title, setup, hint, showPool ) \
	menuDef \
	{ \
		name menuName \
		rect 0 0 640 470 HORIZONTAL_ALIGN_FULLSCREEN VERTICAL_ALIGN_FULLSCREEN \
		focuscolor COLOR_FOCUSED \
		style WINDOW_STYLE_FILLED \
		backcolor 0.03 0.03 0.03 0.99 \
		onEsc { close self; } \
		WAW_FRONTEND_TEXT( start_map_title, 98 49 460 24 HORIZONTAL_ALIGN_LEFT VERTICAL_ALIGN_TOP, text title, TEXTSIZE_DEFAULT, COLOR_TITLE, 1 ) \
		WAW_FRONTEND_TEXT( start_map_hint, 98 78 460 18 HORIZONTAL_ALIGN_LEFT VERTICAL_ALIGN_TOP, text hint, TEXTSIZE_SMALL, COLOR_TEXT, 1 ) \
		WAW_FRONTEND_TEXT( start_map_label, 98 110 250 18 HORIZONTAL_ALIGN_LEFT VERTICAL_ALIGN_TOP, text "START MAP", TEXTSIZE_SMALL, COLOR_FOCUSED, 1 ) \
		WAW_FRONTEND_TEXT( start_pool_label, 404 110 125 18 HORIZONTAL_ALIGN_LEFT VERTICAL_ALIGN_TOP, text "IN ROTATION", TEXTSIZE_SMALL, COLOR_FOCUSED, when( showPool ); ) \
		WAW_FRONTEND_RULE( start_rule, 98 131 400 1 HORIZONTAL_ALIGN_LEFT VERTICAL_ALIGN_TOP, 1 ) \
		GAUNTLET_START_MAP_BUTTON( start_nacht, 140, "Nacht der Untoten", setup, BZ_LAUNCH_NAZI_ZOMBIE_PROTOTYPE, gauntlet_excl_prototype, 1 ) \
		GAUNTLET_START_MAP_BUTTON( start_verruckt, 180, "Verruckt", setup, BZ_LAUNCH_NAZI_ZOMBIE_ASYLUM, gauntlet_excl_asylum, 1 ) \
		GAUNTLET_START_MAP_BUTTON( start_sumpf, 220, "Shi No Numa", setup, BZ_LAUNCH_NAZI_ZOMBIE_SUMPF, gauntlet_excl_sumpf, 1 ) \
		GAUNTLET_START_MAP_BUTTON( start_factory, 260, "Der Riese", setup, BZ_LAUNCH_NAZI_ZOMBIE_FACTORY, gauntlet_excl_factory, 1 ) \
		GAUNTLET_START_MAP_BUTTON( start_kino, 300, "Kino der Toten", setup, BZ_LAUNCH_KINODERTOTEN, gauntlet_excl_kino, when( dvarInt( bz_kino_installed ) == 1 ); ) \
		GAUNTLET_POOL_TOGGLE( gauntlet_excl_prototype, 400, 145, HORIZONTAL_ALIGN_LEFT, showPool ) \
		GAUNTLET_POOL_TOGGLE( gauntlet_excl_asylum, 400, 185, HORIZONTAL_ALIGN_LEFT, showPool ) \
		GAUNTLET_POOL_TOGGLE( gauntlet_excl_sumpf, 400, 225, HORIZONTAL_ALIGN_LEFT, showPool ) \
		GAUNTLET_POOL_TOGGLE( gauntlet_excl_factory, 400, 265, HORIZONTAL_ALIGN_LEFT, showPool ) \
		GAUNTLET_POOL_TOGGLE( gauntlet_excl_kino, 400, 305, HORIZONTAL_ALIGN_LEFT, showPool && dvarInt( bz_kino_installed ) == 1 ) \
		WAW_FRONTEND_TEXT( start_map_back, 98 322 460 18 HORIZONTAL_ALIGN_LEFT VERTICAL_ALIGN_TOP, text "Esc: Back", TEXTSIZE_SMALL, COLOR_TEXT, when( dvarInt( bz_kino_installed ) != 1 ); ) \
		WAW_FRONTEND_TEXT( start_map_back_kino, 98 362 460 18 HORIZONTAL_ALIGN_LEFT VERTICAL_ALIGN_TOP, text "Esc: Back", TEXTSIZE_SMALL, COLOR_TEXT, when( dvarInt( bz_kino_installed ) == 1 ); ) \
	}

#define GAUNTLET_SOLO_START_PICKER open gauntlet_start_map;
#define GAUNTLET_ROGUELITE_SOLO_START_PICKER open roguelite_start_map;

// Classic Mode guard: disables Zombie Gauntlet and Enhanced Mode, clearing all persisted Run dvars.
#define GAUNTLET_CLASSIC_MODE_ACTION \
	GAUNTLET_CLEAR_RUN_STATE_EXEC \
	exec "set waw_game_mode 0; set gauntlet_start_map idle; set gauntlet_enabled 0; set gauntlet_roguelite 0; set bz_enabled 0; set bz_perks_enabled 0; set bz_classes_enabled 0; set bz_pap_enabled 0; set bz_elements_enabled 0; set bz_companions_enabled 0";

// WaW menu actions test one dvar at a time. Resolve a safe target before
// reading either persisted choice, including after the add-on is removed.
#define BZ_RESOLVE_KINO_TARGET \
	setdvar bz_kino_target "nazi_zombie_prototype"; \
	execOnDvarIntValue bz_kino_installed 1 "set bz_kino_target kinodertoten";

// Co-op fresh Run lock: forces Nazi Zombies gametype, the selected Start Map, and unified
// Enhanced Mode whenever Gauntlet is launched with no pending Stage Transition.
#define GAUNTLET_COOP_FRESH_LOCK_ACTION \
	BZ_RESOLVE_KINO_TARGET \
	GAUNTLET_CLEAR_RUN_STATE_EXEC \
	exec "set waw_game_mode 2; set ui_gametype zom; set ui_netGametypeName zom; set zombiemode 1; set arcademode 0; set ui_hostOptions 0; set ui_hostOptionsEnabled 0; set gauntlet_enabled 1; set bz_enabled 1; set bz_perks_enabled 1; set bz_classes_enabled 1; set bz_pap_enabled 1; set bz_elements_enabled 1; set bz_companions_enabled 1"; \
	exec "set ui_mapname nazi_zombie_prototype"; \
	execOnDvarStringValue "gauntlet_start_map" nazi_zombie_prototype "set ui_mapname nazi_zombie_prototype; set gauntlet_excl_prototype 0"; \
	execOnDvarStringValue "gauntlet_start_map" nazi_zombie_asylum "set ui_mapname nazi_zombie_asylum; set gauntlet_excl_asylum 0"; \
	execOnDvarStringValue "gauntlet_start_map" nazi_zombie_sumpf "set ui_mapname nazi_zombie_sumpf; set gauntlet_excl_sumpf 0"; \
	execOnDvarStringValue "gauntlet_start_map" nazi_zombie_factory "set ui_mapname nazi_zombie_factory; set gauntlet_excl_factory 0"; \
	execOnDvarStringValue "gauntlet_start_map" kinodertoten "setfromdvar ui_mapname bz_kino_target; set gauntlet_excl_kino 0"; \
	execOnDvarIntValue gauntlet_roguelite 1 "set waw_game_mode 3";

// Co-op queued Stage launch: re-asserts the queued map from gauntlet_next_map in the host's UI,
// beside GSC SetUINextLevel(), so Start Match never falls back to a previous map (#130).
#define GAUNTLET_COOP_QUEUED_LOCK_ACTION \
	BZ_RESOLVE_KINO_TARGET \
	execOnDvarStringValue "gauntlet_next_map" nazi_zombie_prototype "set ui_mapname nazi_zombie_prototype"; \
	execOnDvarStringValue "gauntlet_next_map" nazi_zombie_asylum "set ui_mapname nazi_zombie_asylum"; \
	execOnDvarStringValue "gauntlet_next_map" nazi_zombie_sumpf "set ui_mapname nazi_zombie_sumpf"; \
	execOnDvarStringValue "gauntlet_next_map" nazi_zombie_factory "set ui_mapname nazi_zombie_factory"; \
	execOnDvarStringValue "gauntlet_next_map" kinodertoten "setfromdvar ui_mapname bz_kino_target"; \
	exec "set ui_gametype zom; set ui_netGametypeName zom; set zombiemode 1; set arcademode 0; set ui_hostOptions 0; set ui_hostOptionsEnabled 0;";

#define GAUNTLET_COOP_QUEUED_START_ACTION \
	GAUNTLET_COOP_QUEUED_LOCK_ACTION \
	exec "set gauntlet_lobby_arrival continue_run; gauntlet_run_id; gauntlet_next_map; ui_mapname; party_playerCount";

// Co-op lobby arrival restore (#130): after exitLevel() returns a party to the Co-op lobby,
// stock menu open / resetServerSettings resets ui_mapname to "mak" and ui_gametype to "cmp".
// Re-assert the active Zombies mode and queued Stage map (or Nacht after Team Wipe), sync it
// to party clients via xupdatepartystate, and dismiss the stock 0-XP After Action popup mid-Run.
#define GAUNTLET_COOP_LOBBY_RESTORE_ACTION \
	BZ_RESOLVE_KINO_TARGET \
	execOnDvarIntValue gauntlet_enabled 0 "set gauntlet_start_map idle"; \
	execOnDvarIntValue bz_enabled 1 "set ui_gametype zom; set ui_netGametypeName zom; set zombiemode 1; set arcademode 0; set ui_hostOptions 0; set ui_hostOptionsEnabled 0"; \
	execOnDvarIntValue gauntlet_enabled 1 "set waw_game_mode 2; set ui_gametype zom; set ui_netGametypeName zom; set zombiemode 1; set arcademode 0; set ui_hostOptions 0; set ui_hostOptionsEnabled 0; set ui_mapname nazi_zombie_prototype"; \
	execOnDvarIntValue gauntlet_roguelite 1 "set waw_game_mode 3"; \
	setdvar bz_restore_map "0"; \
	execNowOnDvarStringValue "bz_lobby_map" nazi_zombie_prototype "set bz_restore_map 1"; \
	execNowOnDvarStringValue "bz_lobby_map" nazi_zombie_asylum "set bz_restore_map 1"; \
	execNowOnDvarStringValue "bz_lobby_map" nazi_zombie_sumpf "set bz_restore_map 1"; \
	execNowOnDvarStringValue "bz_lobby_map" nazi_zombie_factory "set bz_restore_map 1"; \
	execNowOnDvarStringValue "bz_lobby_map" kinodertoten "set bz_restore_map 1"; \
	execOnDvarIntValue bz_restore_map 1 "setfromdvar ui_mapname bz_lobby_map; set ui_gametype zom; set ui_netGametypeName zom; set zombiemode 1; set bz_lobby_map idle"; \
	execOnDvarStringValue "gauntlet_start_map" nazi_zombie_prototype "set ui_mapname nazi_zombie_prototype"; \
	execOnDvarStringValue "gauntlet_start_map" nazi_zombie_asylum "set ui_mapname nazi_zombie_asylum"; \
	execOnDvarStringValue "gauntlet_start_map" nazi_zombie_sumpf "set ui_mapname nazi_zombie_sumpf"; \
	execOnDvarStringValue "gauntlet_start_map" nazi_zombie_factory "set ui_mapname nazi_zombie_factory"; \
	execOnDvarStringValue "gauntlet_start_map" kinodertoten "setfromdvar ui_mapname bz_kino_target"; \
	execOnDvarStringValue "gauntlet_next_map" nazi_zombie_prototype "set ui_mapname nazi_zombie_prototype"; \
	execOnDvarStringValue "gauntlet_next_map" nazi_zombie_asylum "set ui_mapname nazi_zombie_asylum"; \
	execOnDvarStringValue "gauntlet_next_map" nazi_zombie_sumpf "set ui_mapname nazi_zombie_sumpf"; \
	execOnDvarStringValue "gauntlet_next_map" nazi_zombie_factory "set ui_mapname nazi_zombie_factory"; \
	execOnDvarStringValue "gauntlet_next_map" kinodertoten "setfromdvar ui_mapname bz_kino_target"; \
	execNowOnDvarIntValue bz_enabled 1 "set bz_restore_map 1"; \
	execOnDvarIntValue bz_restore_map 1 "xupdatepartystate"; \
	uiScript closeMenuOnDvar "gauntlet_pending_transition" 1 "popup_unlock"; \
	uiScript closeMenuOnDvar "gauntlet_pending_transition" 1 "popup_summary"; \
	uiScript closeMenuOnDvar "gauntlet_pending_transition" 1 "popup_summary_body"; \
	uiScript closeMenuOnDvar "gauntlet_next_map" nazi_zombie_prototype "popup_unlock"; \
	uiScript closeMenuOnDvar "gauntlet_next_map" nazi_zombie_prototype "popup_summary"; \
	uiScript closeMenuOnDvar "gauntlet_next_map" nazi_zombie_prototype "popup_summary_body"; \
	uiScript closeMenuOnDvar "gauntlet_next_map" nazi_zombie_asylum "popup_unlock"; \
	uiScript closeMenuOnDvar "gauntlet_next_map" nazi_zombie_asylum "popup_summary"; \
	uiScript closeMenuOnDvar "gauntlet_next_map" nazi_zombie_asylum "popup_summary_body"; \
	uiScript closeMenuOnDvar "gauntlet_next_map" nazi_zombie_sumpf "popup_unlock"; \
	uiScript closeMenuOnDvar "gauntlet_next_map" nazi_zombie_sumpf "popup_summary"; \
	uiScript closeMenuOnDvar "gauntlet_next_map" nazi_zombie_sumpf "popup_summary_body"; \
	uiScript closeMenuOnDvar "gauntlet_next_map" nazi_zombie_factory "popup_unlock"; \
	uiScript closeMenuOnDvar "gauntlet_next_map" nazi_zombie_factory "popup_summary"; \
	uiScript closeMenuOnDvar "gauntlet_next_map" nazi_zombie_factory "popup_summary_body";

// Co-op Host Setup mode selector action (waw_game_mode: 0=Classic, 1=Enhanced, 2=Gauntlet,
// 3=Gauntlet Roguelite).
// Each mode updates mode gates then clears all persisted Run dvars via setdvar.
#define GAUNTLET_COOP_MODE_ACTION \
	execOnDvarStringValue "ui_mapname" kinodertoten "set ui_mapname nazi_zombie_prototype"; \
	execOnDvarIntValue waw_game_mode 0 "set gauntlet_start_map idle; set gauntlet_enabled 0; set gauntlet_roguelite 0; set bz_enabled 0; set bz_perks_enabled 0; set bz_classes_enabled 0; set bz_pap_enabled 0; set bz_elements_enabled 0; set bz_companions_enabled 0"; \
	execOnDvarIntValue waw_game_mode 1 "set gauntlet_start_map idle; set ui_gametype zom; set ui_netGametypeName zom; set zombiemode 1; set arcademode 0; set ui_hostOptions 0; set ui_hostOptionsEnabled 0; set gauntlet_enabled 0; set gauntlet_roguelite 0; set bz_enabled 1; set bz_perks_enabled 1; set bz_classes_enabled 1; set bz_pap_enabled 1; set bz_elements_enabled 1; set bz_companions_enabled 1"; \
	execOnDvarIntValue waw_game_mode 2 "set ui_gametype zom; set ui_netGametypeName zom; set zombiemode 1; set arcademode 0; set ui_hostOptions 0; set ui_hostOptionsEnabled 0; set gauntlet_start_map nazi_zombie_prototype; set ui_mapname nazi_zombie_prototype; set gauntlet_enabled 1; set gauntlet_roguelite 0; set bz_enabled 1; set bz_perks_enabled 1; set bz_classes_enabled 1; set bz_pap_enabled 1; set bz_elements_enabled 1; set bz_companions_enabled 1"; \
	execOnDvarIntValue waw_game_mode 3 "set ui_gametype zom; set ui_netGametypeName zom; set zombiemode 1; set arcademode 0; set ui_hostOptions 0; set ui_hostOptionsEnabled 0; set gauntlet_start_map nazi_zombie_prototype; set ui_mapname nazi_zombie_prototype; set gauntlet_enabled 1; set gauntlet_roguelite 1; set bz_enabled 1; set bz_perks_enabled 1; set bz_classes_enabled 1; set bz_pap_enabled 1; set bz_elements_enabled 1; set bz_companions_enabled 1"; \
	GAUNTLET_CLEAR_RUN_STATE_EXEC

#define GAUNTLET_FRESH ( dvarInt( gauntlet_enabled ) == 1 && dvarInt( gauntlet_pending_transition ) == 0 )
#define GAUNTLET_FRESH_VISIBLE when( GAUNTLET_FRESH );
#define GAUNTLET_QUEUED ( dvarInt( gauntlet_enabled ) == 1 && dvarInt( gauntlet_pending_transition ) == 1 )
#define GAUNTLET_QUEUED_VISIBLE when( GAUNTLET_QUEUED );
#define GAUNTLET_PLAIN_FRESH_VISIBLE when( dvarInt( gauntlet_enabled ) == 1 && dvarInt( gauntlet_roguelite ) == 0 && dvarInt( gauntlet_pending_transition ) == 0 );
#define GAUNTLET_PLAIN_QUEUED_VISIBLE when( dvarInt( gauntlet_enabled ) == 1 && dvarInt( gauntlet_roguelite ) == 0 && dvarInt( gauntlet_pending_transition ) == 1 );
#define GAUNTLET_ROGUELITE_FRESH_VISIBLE when( dvarInt( gauntlet_enabled ) == 1 && dvarInt( gauntlet_roguelite ) == 1 && dvarInt( gauntlet_pending_transition ) == 0 );
#define GAUNTLET_ROGUELITE_QUEUED_VISIBLE when( dvarInt( gauntlet_enabled ) == 1 && dvarInt( gauntlet_roguelite ) == 1 && dvarInt( gauntlet_pending_transition ) == 1 );

// Only changing the selection resets the Run. The selected row remains visible.
#define GAUNTLET_COOP_SETUP_CHOICE( itemName, y, mode, label, summary ) \
	itemDef \
	{ \
		name            itemName \
		type            ITEM_TYPE_BUTTON \
		rect            46 y 307 30 HORIZONTAL_ALIGN_LEFT VERTICAL_ALIGN_TOP \
		text            label \
		textfont        UI_FONT_NORMAL \
		textscale       TEXTSIZE_DEFAULT \
		textstyle       ITEM_TEXTSTYLE_SHADOWED \
		textalignx      6 \
		textaligny      14 \
		forecolor       COLOR_TEXT \
		visible         when( dvarInt( waw_game_mode ) != mode ); \
		mouseEnter      { play "mouse_over"; } \
		action          { play "mouse_click"; setdvar waw_game_mode mode; GAUNTLET_COOP_MODE_ACTION } \
	} \
	WAW_FRONTEND_TEXT( mode_current, 52 (y - 4) 175 16 HORIZONTAL_ALIGN_LEFT VERTICAL_ALIGN_TOP, text label, TEXTSIZE_DEFAULT, COLOR_TEXT, when( dvarInt( waw_game_mode ) == mode ); ) \
	WAW_FRONTEND_TEXT( mode_selected, 240 (y - 1) 100 16 HORIZONTAL_ALIGN_LEFT VERTICAL_ALIGN_TOP, text "SELECTED", TEXTSIZE_SMALL, COLOR_FOCUSED, when( dvarInt( waw_game_mode ) == mode ); ) \
	WAW_FRONTEND_TEXT( mode_summary, 52 (y + 15) 301 16 HORIZONTAL_ALIGN_LEFT VERTICAL_ALIGN_TOP, text summary, TEXTSIZE_SMALL, COLOR_TEXT, 1 )

#define GAUNTLET_COOP_SETUP_CHOICES \
	GAUNTLET_COOP_SETUP_CHOICE( mode_classic, 76, 0, "Classic Mode", "Original Zombies rules on one map." ) \
	GAUNTLET_COOP_SETUP_CHOICE( mode_enhanced, 106, 1, "Enhanced Mode", "One map with new perks, classes, gear and Companions." ) \
	GAUNTLET_COOP_SETUP_CHOICE( mode_gauntlet, 136, 2, "Zombie Gauntlet", "Enhanced Mode, random Next Maps and continuous rounds." ) \
	GAUNTLET_COOP_SETUP_CHOICE( mode_roguelite, 166, 3, "Gauntlet Roguelite", "Zombie Gauntlet with random Perk Machines on each map." )

// The stock map table has no Kino row. Use our material directly.
#define BZ_COOP_MAP_PREVIEW( mapDvar, condition ) \
	PREPROC_SHADER_DRAW_ALIGNED_VIS( -260 75 200 135 HORIZONTAL_ALIGN_RIGHT VERTICAL_ALIGN_TOP, 0 0, tableLookup( "maps/mapsTable.csv", 0, dvarString( mapDvar ), 4 ), 1 1 1 1, 0, 0, 0 0 0 0, when( condition && dvarString( mapDvar ) != "kinodertoten" ); ) \
	PREPROC_SHADER_DRAW_ALIGNED_VIS( -260 75 200 135 HORIZONTAL_ALIGN_RIGHT VERTICAL_ALIGN_TOP, 0 0, "menu_map_kinodertoten", 1 1 1 1, 0, 0, 0 0 0 0, when( condition && dvarInt( bz_kino_installed ) == 1 && dvarString( mapDvar ) == "kinodertoten" ); )

// The stock feeder cannot select an external map. In Enhanced Mode with
// Kino installed, use the same rows as a fresh Run and remember the choice
// separately from the feeder, which acceptServerSettings can overwrite.
#define BZ_COOP_CUSTOM_PICKER ( dvarInt( bz_kino_installed ) == 1 && dvarInt( bz_enabled ) == 1 && dvarInt( gauntlet_enabled ) == 0 )
#define BZ_COOP_STOCK_PICKER when( dvarInt( gauntlet_enabled ) == 0 && ( dvarInt( bz_enabled ) == 0 || dvarInt( bz_kino_installed ) != 1 ) );
#define BZ_COOP_PICKING ( BZ_COOP_CUSTOM_PICKER || GAUNTLET_FRESH )
#define BZ_COOP_PICK_VISIBLE when( BZ_COOP_PICKING );
#define BZ_COOP_KINO_VISIBLE when( BZ_COOP_PICKING && dvarInt( bz_kino_installed ) == 1 );

// Seed the Enhanced picker from the lobby. Ignore campaign and unknown map IDs.
#define BZ_COOP_INIT_PICKER \
	BZ_RESOLVE_KINO_TARGET \
	setdvar bz_coop_map "nazi_zombie_prototype"; \
	execOnDvarStringValue "ui_mapname" nazi_zombie_asylum "set bz_coop_map nazi_zombie_asylum"; \
	execOnDvarStringValue "ui_mapname" nazi_zombie_sumpf "set bz_coop_map nazi_zombie_sumpf"; \
	execOnDvarStringValue "ui_mapname" nazi_zombie_factory "set bz_coop_map nazi_zombie_factory"; \
	execOnDvarStringValue "ui_mapname" kinodertoten "setfromdvar bz_coop_map bz_kino_target";

#define GAUNTLET_COOP_START_MAP_BUTTON( itemName, y, label, mapName, exclusion, visibility ) \
	itemDef \
	{ \
		rect -260 y 132 22 HORIZONTAL_ALIGN_RIGHT VERTICAL_ALIGN_TOP \
		style WINDOW_STYLE_FILLED \
		backcolor 0.95 0.63 0.18 0.26 \
		visible when( BZ_COOP_PICKING && ( ( GAUNTLET_FRESH && dvarString( ui_mapname ) == mapName ) || ( BZ_COOP_CUSTOM_PICKER && dvarString( bz_coop_map ) == mapName ) ) ); \
		decoration \
	} \
	itemDef \
	{ \
		name itemName \
		type ITEM_TYPE_BUTTON \
		rect -260 y 132 22 HORIZONTAL_ALIGN_RIGHT VERTICAL_ALIGN_TOP \
		text label \
		textfont UI_FONT_NORMAL \
		textscale TEXTSIZE_SMALL \
		textstyle ITEM_TEXTSTYLE_SHADOWED \
		textalignx 6 \
		textaligny 16 \
		forecolor COLOR_TEXT \
		visible visibility \
		mouseEnter { play "mouse_over"; } \
		action { play "mouse_click"; execNowOnDvarIntValue gauntlet_enabled 1 "set exclusion 0"; setdvar gauntlet_start_map mapName; setdvar ui_mapname mapName; setdvar bz_coop_map mapName; } \
	}

#define GAUNTLET_COOP_SETUP_LOCKED_MAP_BOX \
	WAW_FRONTEND_RULE( gauntlet_maplock_bg, -260 211 200 1 HORIZONTAL_ALIGN_RIGHT VERTICAL_ALIGN_TOP, when( dvarInt( gauntlet_enabled ) == 1 || BZ_COOP_CUSTOM_PICKER ); ) \
	BZ_COOP_MAP_PREVIEW( ui_mapname, GAUNTLET_FRESH ) \
	BZ_COOP_MAP_PREVIEW( gauntlet_next_map, GAUNTLET_QUEUED ) \
	BZ_COOP_MAP_PREVIEW( bz_coop_map, BZ_COOP_CUSTOM_PICKER ) \
	WAW_FRONTEND_TEXT( bz_map_title, -260 220 200 20 HORIZONTAL_ALIGN_RIGHT VERTICAL_ALIGN_TOP, text "Choose Map", TEXTSIZE_DEFAULT, COLOR_TITLE, when( BZ_COOP_CUSTOM_PICKER ); ) \
	WAW_FRONTEND_TEXT( gauntlet_maplock_title, -260 220 200 20 HORIZONTAL_ALIGN_RIGHT VERTICAL_ALIGN_TOP, text "START MAP", TEXTSIZE_SMALL, COLOR_FOCUSED, GAUNTLET_FRESH_VISIBLE ) \
	WAW_FRONTEND_TEXT( gauntlet_pool_title, -121 220 100 20 HORIZONTAL_ALIGN_RIGHT VERTICAL_ALIGN_TOP, text "IN ROTATION", TEXTSIZE_SMALL, COLOR_FOCUSED, GAUNTLET_FRESH_VISIBLE ) \
	GAUNTLET_COOP_START_MAP_BUTTON( start_nacht, 245, "Nacht der Untoten", "nazi_zombie_prototype", gauntlet_excl_prototype, BZ_COOP_PICK_VISIBLE ) \
	GAUNTLET_COOP_START_MAP_BUTTON( start_verruckt, 269, "Verruckt", "nazi_zombie_asylum", gauntlet_excl_asylum, BZ_COOP_PICK_VISIBLE ) \
	GAUNTLET_COOP_START_MAP_BUTTON( start_sumpf, 293, "Shi No Numa", "nazi_zombie_sumpf", gauntlet_excl_sumpf, BZ_COOP_PICK_VISIBLE ) \
	GAUNTLET_COOP_START_MAP_BUTTON( start_factory, 317, "Der Riese", "nazi_zombie_factory", gauntlet_excl_factory, BZ_COOP_PICK_VISIBLE ) \
	GAUNTLET_COOP_START_MAP_BUTTON( start_kino, 341, "Kino der Toten", "kinodertoten", gauntlet_excl_kino, BZ_COOP_KINO_VISIBLE ) \
	GAUNTLET_POOL_TOGGLE( gauntlet_excl_prototype, -125, 245, HORIZONTAL_ALIGN_RIGHT, GAUNTLET_FRESH ) \
	GAUNTLET_POOL_TOGGLE( gauntlet_excl_asylum, -125, 269, HORIZONTAL_ALIGN_RIGHT, GAUNTLET_FRESH ) \
	GAUNTLET_POOL_TOGGLE( gauntlet_excl_sumpf, -125, 293, HORIZONTAL_ALIGN_RIGHT, GAUNTLET_FRESH ) \
	GAUNTLET_POOL_TOGGLE( gauntlet_excl_factory, -125, 317, HORIZONTAL_ALIGN_RIGHT, GAUNTLET_FRESH ) \
	GAUNTLET_POOL_TOGGLE( gauntlet_excl_kino, -125, 341, HORIZONTAL_ALIGN_RIGHT, GAUNTLET_FRESH && dvarInt( bz_kino_installed ) == 1 ) \
	WAW_FRONTEND_TEXT( gauntlet_maplock_queued_title, -260 220 200 20 HORIZONTAL_ALIGN_RIGHT VERTICAL_ALIGN_TOP, text "Queued Stage", TEXTSIZE_DEFAULT, COLOR_TITLE, GAUNTLET_QUEUED_VISIBLE ) \
	WAW_FRONTEND_TEXT( gauntlet_maplock_queued, -260 245 200 50 HORIZONTAL_ALIGN_RIGHT VERTICAL_ALIGN_TOP, exp text( dvarString( "gauntlet_lobby_status" ) ); autowrapped, TEXTSIZE_SMALL, COLOR_TEXT, GAUNTLET_QUEUED_VISIBLE ) \
	WAW_FRONTEND_TEXT( gauntlet_maplock_queued_hint, -260 289 200 16 HORIZONTAL_ALIGN_RIGHT VERTICAL_ALIGN_TOP, text "Applying keeps the queued Run.", TEXTSIZE_SMALL, COLOR_TEXT, GAUNTLET_QUEUED_VISIBLE ) \
	WAW_FRONTEND_TEXT( gauntlet_maplock_queued_warning, -260 305 200 16 HORIZONTAL_ALIGN_RIGHT VERTICAL_ALIGN_TOP, text "Changing modes clears it.", TEXTSIZE_SMALL, COLOR_TEXT, GAUNTLET_QUEUED_VISIBLE )

// Co-op lobby state in the space between the stock actions and preview.
#define GAUNTLET_COOP_LOBBY_STATUS_PANEL( px, py, pw ) \
	WAW_FRONTEND_RULE( gauntlet_lobby_banner_bg, px (py - 5) pw 1 HORIZONTAL_ALIGN_LEFT VERTICAL_ALIGN_TOP, GAUNTLET_FRESH_VISIBLE ) \
	WAW_FRONTEND_RULE( gauntlet_lobby_queued_bz_bg, px (py - 5) pw 1 HORIZONTAL_ALIGN_LEFT VERTICAL_ALIGN_TOP, GAUNTLET_QUEUED_VISIBLE ) \
	WAW_FRONTEND_TEXT( gauntlet_lobby_title, px py pw 18 HORIZONTAL_ALIGN_LEFT VERTICAL_ALIGN_TOP, text "ZOMBIE GAUNTLET", TEXTSIZE_DEFAULT, COLOR_TITLE, GAUNTLET_PLAIN_FRESH_VISIBLE ) \
	WAW_FRONTEND_TEXT( gauntlet_lobby_queued_bz_text, px py pw 18 HORIZONTAL_ALIGN_LEFT VERTICAL_ALIGN_TOP, text "ZOMBIE GAUNTLET - RUN QUEUED", TEXTSIZE_DEFAULT, COLOR_TITLE, GAUNTLET_PLAIN_QUEUED_VISIBLE ) \
	WAW_FRONTEND_TEXT( gauntlet_lobby_roguelite_title, px py pw 18 HORIZONTAL_ALIGN_LEFT VERTICAL_ALIGN_TOP, text "GAUNTLET ROGUELITE", TEXTSIZE_DEFAULT, COLOR_TITLE, GAUNTLET_ROGUELITE_FRESH_VISIBLE ) \
	WAW_FRONTEND_TEXT( gauntlet_lobby_roguelite_queued, px py pw 18 HORIZONTAL_ALIGN_LEFT VERTICAL_ALIGN_TOP, text "GAUNTLET ROGUELITE - RUN QUEUED", TEXTSIZE_DEFAULT, COLOR_TITLE, GAUNTLET_ROGUELITE_QUEUED_VISIBLE ) \
	WAW_FRONTEND_TEXT( gauntlet_lobby_fresh_status, px (py + 19) pw 18 HORIZONTAL_ALIGN_LEFT VERTICAL_ALIGN_TOP, text "Cycle 1 / Stage 1 - Start Map in Host Setup", TEXTSIZE_SMALL, COLOR_TEXT, GAUNTLET_FRESH_VISIBLE ) \
	WAW_FRONTEND_TEXT( gauntlet_lobby_queued_status, px (py + 19) pw 18 HORIZONTAL_ALIGN_LEFT VERTICAL_ALIGN_TOP, exp text( dvarString( "gauntlet_lobby_status" ) );, TEXTSIZE_SMALL, COLOR_TEXT, GAUNTLET_QUEUED_VISIBLE )

// Host opens the lobby after the launcher's cfg and profile initialization.
// The guest profile clears password, so copy the same session's g_password
// after profile selection. Keep the value out of menu commands and archives.
#define BZ_KINO_LAN_BOOT \
	execNowOnDvarIntValue ui_playerProfileAlreadyChosen 1 "setfromdvar bz_kino_launch bz_kino_boot"; \
	execOnDvarStringValue "bz_kino_launch" host "set bz_kino_boot idle; set bz_kino_launch idle; set systemlink 1; set onlinegame 1; exec default_systemlink.cfg; set party_maxplayers 4; set xblive_privatematch 1; set xblive_rankedmatch 0; set party_timerVisible 0; xstartprivateparty; set ui_mptype 0; set sv_privateclients 1; xstartpublicpartyhost; set bz_kino_host_boot 1; openmenu menu_xboxlive_lobby"; \
	execOnDvarStringValue "bz_kino_launch" guest "set bz_kino_boot idle; set bz_kino_launch idle; set systemlink 0; set onlinegame 1; set ui_netSource 0; set ui_mptype 0; set logfile 0; setfromdvar password g_password; set logfile 2; openmenu pc_join_unranked";

// The launcher menu's Host LAN button matches --coop. Reuse the current
// process if Kino is mounted, otherwise request the matching package.
#define BZ_KINO_MANUAL_HOST \
	BZ_COOP_ACCEPT_ACTION \
	execOnDvarIntValue bz_kino_mounted 0 "set bz_kino_request coop; quit"; \
	execNowOnDvarIntValue bz_kino_mounted 1 "set bz_kino_boot host; set bz_lobby_map kinodertoten; set ui_mapname kinodertoten"; \
	BZ_KINO_LAN_BOOT

// Accepting the already mounted Kino map must not close a live LAN lobby.
#define BZ_KINO_COOP_REQUEST( selected ) \
	setdvar bz_kino_relaunch "idle"; \
	setdvar bz_kino_stock "idle"; \
	execNowOnDvarStringValue selected kinodertoten "set bz_kino_relaunch kino"; \
	execNowOnDvarStringValue selected nazi_zombie_prototype "set bz_kino_stock nazi_zombie_prototype"; \
	execNowOnDvarStringValue selected nazi_zombie_asylum "set bz_kino_stock nazi_zombie_asylum"; \
	execNowOnDvarStringValue selected nazi_zombie_sumpf "set bz_kino_stock nazi_zombie_sumpf"; \
	execNowOnDvarStringValue selected nazi_zombie_factory "set bz_kino_stock nazi_zombie_factory"; \
	execNowOnDvarIntValue bz_kino_mounted 1 "setfromdvar bz_kino_relaunch bz_kino_stock"; \
	execOnDvarStringValue "bz_kino_relaunch" kino "set bz_kino_request coop; quit"; \
	execOnDvarStringValue "bz_kino_relaunch" nazi_zombie_prototype "set bz_kino_request coop:nazi_zombie_prototype; quit"; \
	execOnDvarStringValue "bz_kino_relaunch" nazi_zombie_asylum "set bz_kino_request coop:nazi_zombie_asylum; quit"; \
	execOnDvarStringValue "bz_kino_relaunch" nazi_zombie_sumpf "set bz_kino_request coop:nazi_zombie_sumpf; quit"; \
	execOnDvarStringValue "bz_kino_relaunch" nazi_zombie_factory "set bz_kino_request coop:nazi_zombie_factory; quit";
