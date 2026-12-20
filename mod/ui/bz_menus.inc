// Shared Enhanced Mode (Base Zombies) UI macros for Call of Duty: World at War 1.7 menus.
// Included by mod/ui/gauntlet_menus.inc (and therefore pc_gamesetup_coop.menu and
// build-patched stock menus: main.menu, levels.menu, xboxlive_lobby.menu, systemlink_lobby.menu).
// Strictly ASCII-only strings and balanced braces.

#define BZ_COLOR_ACCENT		0.45 0.88 1.0 1
#define BZ_COLOR_SUBTEXT	0.88 0.94 1.0 0.92

// Classic Mode guard: explicitly disables Base Zombies master gate and all subsystem gates.
#define BZ_CLASSIC_MODE_ACTION \
	exec "set gauntlet_roguelite 0; set bz_enabled 0; set bz_perks_enabled 0; set bz_classes_enabled 0; set bz_pap_enabled 0; set bz_elements_enabled 0; set bz_companions_enabled 0";

// The direct entries and the optional five-map picker share exactly the same gates.
#define BZ_SOLO_SETUP_ACTION \
	setdvar credits "0"; \
	setdvar credits_active "0"; \
	GAUNTLET_CLEAR_RUN_STATE_EXEC \
	setdvar gauntlet_enabled "0"; \
	exec "set onlinegame 0; set systemlink 0; set splitscreen 0; set arcademode 0; set zombiemode 1; set gauntlet_enabled 0; set gauntlet_roguelite 0; set bz_enabled 1; set bz_perks_enabled 1; set bz_classes_enabled 1; set bz_pap_enabled 1; set bz_elements_enabled 1; set bz_companions_enabled 1";

#define BZ_LAUNCH_NAZI_ZOMBIE_PROTOTYPE \
	execOnDvarIntValue bz_kino_mounted 0 "map nazi_zombie_prototype"; \
	execOnDvarIntValue bz_kino_mounted 1 "set bz_kino_request solo:nazi_zombie_prototype; quit";
#define BZ_LAUNCH_NAZI_ZOMBIE_ASYLUM \
	execOnDvarIntValue bz_kino_mounted 0 "map nazi_zombie_asylum"; \
	execOnDvarIntValue bz_kino_mounted 1 "set bz_kino_request solo:nazi_zombie_asylum; quit";
#define BZ_LAUNCH_NAZI_ZOMBIE_SUMPF \
	execOnDvarIntValue bz_kino_mounted 0 "map nazi_zombie_sumpf"; \
	execOnDvarIntValue bz_kino_mounted 1 "set bz_kino_request solo:nazi_zombie_sumpf; quit";
#define BZ_LAUNCH_NAZI_ZOMBIE_FACTORY \
	execOnDvarIntValue bz_kino_mounted 0 "map nazi_zombie_factory"; \
	execOnDvarIntValue bz_kino_mounted 1 "set bz_kino_request solo:nazi_zombie_factory; quit";
#define BZ_LAUNCH_KINODERTOTEN \
	execOnDvarIntValue bz_kino_mounted 0 "set bz_kino_request solo; quit"; \
	execOnDvarIntValue bz_kino_mounted 1 "map kinodertoten";

#define BZ_SOLO_START_ACTION BZ_SOLO_SETUP_ACTION BZ_LAUNCH_NAZI_ZOMBIE_FACTORY
#define BZ_SOLO_START_PROTOTYPE_ACTION BZ_SOLO_SETUP_ACTION BZ_LAUNCH_NAZI_ZOMBIE_PROTOTYPE
#define BZ_SOLO_START_ASYLUM_ACTION BZ_SOLO_SETUP_ACTION BZ_LAUNCH_NAZI_ZOMBIE_ASYLUM
#define BZ_SOLO_START_SUMPF_ACTION BZ_SOLO_SETUP_ACTION BZ_LAUNCH_NAZI_ZOMBIE_SUMPF
#define BZ_SOLO_START_KINO_ACTION BZ_SOLO_SETUP_ACTION BZ_LAUNCH_KINODERTOTEN
#define BZ_SOLO_START_PICKER open enhanced_start_map;

// Co-op Host Setup accept action when single-map Enhanced Mode is active.
#define BZ_COOP_ACCEPT_ACTION \
	GAUNTLET_CLEAR_RUN_STATE_EXEC \
	exec "set waw_game_mode 1; set ui_gametype zom; set ui_netGametypeName zom; set zombiemode 1; set arcademode 0; set ui_hostOptions 0; set ui_hostOptionsEnabled 0; set gauntlet_enabled 0; set gauntlet_roguelite 0; set bz_enabled 1; set bz_perks_enabled 1; set bz_classes_enabled 1; set bz_pap_enabled 1; set bz_elements_enabled 1; set bz_companions_enabled 1";

// Use stock font, shadow, and foreground for text over the front-end background.
#define WAW_FRONTEND_TEXT( itemName, itemRect, content, size, color, visibility ) \
	itemDef \
	{ \
		name            itemName \
		type            ITEM_TYPE_TEXT \
		rect            itemRect \
		content \
		textfont        UI_FONT_NORMAL \
		textscale       size \
		textstyle       ITEM_TEXTSTYLE_SHADOWED \
		textalign       ITEM_ALIGN_TOP_LEFT \
		forecolor       color \
		visible         visibility \
		decoration \
	}

// Match the faint stock separators with a rule above the lobby status.
#define WAW_FRONTEND_RULE( itemName, itemRect, visibility ) \
	itemDef \
	{ \
		name            itemName \
		rect            itemRect \
		style           WINDOW_STYLE_SHADER \
		background      "menu_white_line_faded" \
		forecolor       1 1 1 0.45 \
		visible         visibility \
		decoration \
	}

#define BZ_LOBBY_ENHANCED_VISIBLE when( dvarInt( bz_enabled ) == 1 && dvarInt( gauntlet_enabled ) == 0 );

// Keep the build ID visible to both hosts and clean-profile guests.
#define BZ_COOP_LOBBY_STATUS_PANEL( px, py, pw ) \
	WAW_FRONTEND_RULE( bz_lobby_banner_bg, px (py - 5) pw 1 HORIZONTAL_ALIGN_LEFT VERTICAL_ALIGN_TOP, BZ_LOBBY_ENHANCED_VISIBLE ) \
	WAW_FRONTEND_TEXT( bz_lobby_title, px py pw 18 HORIZONTAL_ALIGN_LEFT VERTICAL_ALIGN_TOP, text "ENHANCED MODE", TEXTSIZE_DEFAULT, COLOR_TITLE, BZ_LOBBY_ENHANCED_VISIBLE ) \
	WAW_FRONTEND_TEXT( bz_lobby_status_text, px (py + 19) pw 18 HORIZONTAL_ALIGN_LEFT VERTICAL_ALIGN_TOP, text "Perks, classes, gear and Companions.", TEXTSIZE_SMALL, COLOR_TEXT, BZ_LOBBY_ENHANCED_VISIBLE ) \
	WAW_FRONTEND_TEXT( bz_lobby_kino_map, GAMEINFO_ORIGIN 110 16 CHOICE_HORIZONTAL_ALIGN VERTICAL_ALIGN_TOP, origin 96 141 text "Kino der Toten", TEXTSIZE_SMALL, COLOR_FOCUSED, when( dvarInt( bz_kino_installed ) == 1 && dvarInt( bz_enabled ) == 1 && dvarString( ui_mapname ) == "kinodertoten" ); ) \
	WAW_FRONTEND_TEXT( bz_lobby_build_text, -66 -22 155 16 HORIZONTAL_ALIGN_CENTER VERTICAL_ALIGN_BOTTOM, text "BUILD: 0.29.0-dev", TEXTSIZE_SMALL, COLOR_TEXT, 1 )

// Leave space for GAUNTLET ROGUELITE and its shadow on the 640-wide menu canvas.
#define WAW_SOLO_SUMMARY_VIS( itemIndex, summary, condition ) \
	WAW_FRONTEND_TEXT( solo_mode_summary, 252 (CHOICE_Y( itemIndex ) + 3) 365 18 HORIZONTAL_ALIGN_LEFT VERTICAL_ALIGN_TOP, text summary, TEXTSIZE_SMALL, COLOR_TEXT, when( !localvarBool( ui_hideBack ) && condition ); )

#define WAW_SOLO_SUMMARY( itemIndex, summary ) WAW_SOLO_SUMMARY_VIS( itemIndex, summary, 1 )

// Solo Nazi Zombies level entry with a unique preview group key (p_id) separate from
// the stock loadscreen shader (p_shader_map), preventing preview title/description
// text overlap with stock map entries in ui/levels.menu (levels_unlock).
#define BZ_ZOMBIE_CHOICE_BUTTON( itemNum, textArg, action, p_id, p_shader_map, pdesc, offset, action2 ) \
	CHOICE_BUTTON_FOCUS_VIS( itemNum, textArg, action, LOCAL_MAP_SHOW( p_id, textArg, offset, action2 );, ;, when( dvarString( language ) != "german" && NOT_CHEAT_CONDITION ) ) \
	PREPROC_SHADER_DRAW_ALIGNED_VIS( 0 -160 275 164 HORIZONTAL_ALIGN_CENTER VERTICAL_ALIGN_CENTER, 0 5, "loadscreen_"p_shader_map, 1 1 1 1, 0, 0, 0 0 0 0, when( dvarString( language ) != "german" && NOT_CHEAT_CONDITION ) name "image_"p_id group "map_image_group" ) \
	CHOICE_POPMENU_TITLE_VIS( textArg, when( dvarString( language ) != "german" && NOT_CHEAT_CONDITION ) name "image_"p_id group "map_image_group" rect 0 -55 275 164 HORIZONTAL_ALIGN_CENTER VERTICAL_ALIGN_CENTER forecolor MENU_GOLD ) \
	CHOICE_POPMENU_SUBTITLE_ALIGN_VIS( pdesc, ITEM_ALIGN_LEFT, when( dvarString( language ) != "german" && NOT_CHEAT_CONDITION ) name "image_"p_id group "map_image_group" rect 0 56 275 164 HORIZONTAL_ALIGN_CENTER VERTICAL_ALIGN_CENTER )

// Kino has no campaign index. Keep its image and description in the same focus group.
#define BZ_KINO_LEVEL_VISIBLE when( dvarInt( bz_kino_installed ) == 1 && dvarString( language ) != "german" && NOT_CHEAT_CONDITION )
#define BZ_KINO_LEVEL_PREVIEW \
	PREPROC_SHADER_DRAW_ALIGNED_VIS( 0 -160 275 164 HORIZONTAL_ALIGN_CENTER VERTICAL_ALIGN_CENTER, 0 5, "menu_map_kinodertoten", 1 1 1 1, 0, 0, 0 0 0 0, BZ_KINO_LEVEL_VISIBLE name "image_bz_kino" group "map_image_group" ) \
	CHOICE_POPMENU_TITLE_VIS( "Kino der Toten", BZ_KINO_LEVEL_VISIBLE name "image_bz_kino" group "map_image_group" rect 0 -55 275 164 HORIZONTAL_ALIGN_CENTER VERTICAL_ALIGN_CENTER forecolor MENU_GOLD ) \
	CHOICE_POPMENU_SUBTITLE_ALIGN_VIS( "Survive the theater. Look for the four Stations in the lobby.", ITEM_ALIGN_LEFT, BZ_KINO_LEVEL_VISIBLE name "image_bz_kino" group "map_image_group" rect 0 56 275 164 HORIZONTAL_ALIGN_CENTER VERTICAL_ALIGN_CENTER )

#define BZ_KINO_LOBBY_PREVIEW \
	PREPROC_SHADER_DRAW_ALIGNED_VIS( GAMEINFO_ORIGIN GAMEINFO_WIDTH2 GAMEINFO_HEIGHT CHOICE_HORIZONTAL_ALIGN VERTICAL_ALIGN_TOP, 0 20, "menu_map_kinodertoten", 1 1 1 1, 0, 0, 0 0 0 0, when( dvarInt( bz_kino_installed ) == 1 && dvarString( ui_mapname ) == "kinodertoten" ); )
