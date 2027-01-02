# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The overlays and media in ``templates/`` and ``assets/`` that come with the app.

They share their folders with the user's own files. Restoring a backup needs to tell them apart:
the app's files keep the installed version, the user's come from the backup. Of ``default_assets``
only the media is listed: the file picker lets people add their own pictures, sounds and fonts there.

After adding or removing one, commit it and run ``python tests/modules/test_shipped_files.py``.
"""

from __future__ import annotations

from typing import Set

# folder: names (a space in a name is written as %20)
SHIPPED = {
    "assets/bitboss": """
        default_avatar.png ff7_boss_death.mp3
    """,
    "assets/bitcounter": """
        cheer1.gif cheer100.gif cheer1000.gif cheer10000.gif cheer100000.gif cheer5000.gif
    """,
    "assets/default_assets/fonts": """
        AlfaSlabOne-Regular.ttf AmaticSC-Bold.ttf AmaticSC-Regular.ttf Anton-Regular.ttf BAUHS93.TTF
        BerkshireSwash-Regular.ttf CASTELAR.TTF Candara.ttf Candarab.ttf Candarai.ttf
        Cinzel-VariableFont_wght.ttf Creepster-Regular.ttf DancingScript-VariableFont_wght.ttf
        DeliciousHandrawn-Regular.ttf Fasthand-Regular.ttf GajrajOne-Regular.ttf
        GhostsItalcPersonalUseBoldItalic-GOo8O.ttf Glazkrak.otf GreatVibes-Regular.ttf Hanalei-Regular.ttf
        Highway%20To%20Heck.otf IndieFlower-Regular.ttf Lobster-Regular.ttf LuckiestGuy-Regular.ttf
        Monoton-Regular.ttf OpenSans-Italic-VariableFont_wdth,wght.ttf OpenSans-VariableFont_wdth,wght.ttf
        PARCHM.TTF Pacifico-Regular.ttf PermanentMarker-Regular.ttf Pijamas-ejPO.ttf Reactor7.ttf Renogare.ttf
        Roboto-Bold.ttf Roboto-Italic.ttf Roboto-Regular.ttf Roboto-ThinItalic.ttf RubikGemstones-Regular.ttf
        RubikIso-Regular.ttf SHOWG.TTF STENCIL.TTF Sacramento-Regular.ttf Sitka.ttc SitkaB.ttc SitkaI.ttc
        SitkaZ.ttc SixCaps-Regular.ttf Staatliches-Regular.ttf TEMPSITC.TTF TektonPro-Bold.otf
        TektonPro-BoldCond.otf TektonPro-BoldExt.otf TektonPro-BoldObl.otf TheYeti-6YXXY.ttf
        TitilliumWeb-Black.ttf TitilliumWeb-Bold.ttf TitilliumWeb-BoldItalic.ttf TitilliumWeb-ExtraLight.ttf
        TitilliumWeb-ExtraLightItalic.ttf TitilliumWeb-Italic.ttf TitilliumWeb-Light.ttf
        TitilliumWeb-LightItalic.ttf TitilliumWeb-Regular.ttf TitilliumWeb-SemiBold.ttf
        TitilliumWeb-SemiBoldItalic.ttf Trajan%20Pro%20Regular.ttf TrajanPro-Bold.otf TrajanPro-Regular.otf
        VLADIMIR.TTF Zeyada-Regular.ttf calibri.ttf calibrib.ttf calibrii.ttf cambria.ttc cambriab.ttf
        cambriai.ttf constan.ttf constanb.ttf constani.ttf segoeui.ttf segoeuib.ttf segoeuii.ttf sylfaen.ttf
        verdana.ttf verdanab.ttf verdanai.ttf
    """,
    "assets/default_assets/icons": """
        Mycelian.ico
    """,
    "assets/default_assets/images": """
        Mycelian.png NoAlbumArt.jpeg PauseBtn.png PauseBtnDM.png PlayBtn.png PlayBtnDM.png cheer1.gif
        cheer100.gif cheer1000.gif cheer10000.gif cheer100000.gif cheer5000.gif notconnected.png notingame.png
        pause.png platinum.png steam_perfect.svg
    """,
    "assets/default_assets/images/game_hooks": """
        factorio.jpg ff7.jpg
    """,
    "assets/default_assets/spore_studio/hype_cup": """
        coin_bronze.svg coin_gold.svg coin_silver.svg crown.svg flame.svg gift.svg heart.svg points.svg
        raid.svg star.svg train.svg
    """,
    "assets/ff7": """
        accessory_names_en.json aerith.png armor_materia_slot_types.json armor_names_en.json barrett.png
        battle_log_names_en.json blue_materia.png caitsith.png cid.png cloud.png equip_allowlists.json
        green_materia.png item_names_en.json linked_slots.png materia_names_en.json materia_orb_by_id.json
        purple_materia.png red13.png red_materia.png sephiroth.png single_slot.png tifa.png vincent.png
        weapon_materia_slot_types.json weapon_names_en.json yellow_materia.png youngcloud.png yuffie.png
    """,
    "assets/pausedalerts": """
        PlayBtnDM.png pause.png
    """,
    "assets/roulette": """
        click.mp3 result.mp3
    """,
    "assets/trophies": """
        notconnected.png platinum.png
    """,
    "templates/_boilerplates": """
        instant_alert.html instant_alert.json queue_alert.html queue_alert.json spore_anim_runtime.js
        spore_data_runtime.js
    """,
    "templates/_spore": """
        archipelago.spore.json be_right_back.spore.json bitcounter.spore.json giveaway.spore.json
        hype_cup.spore.json poll.spore.json predictions.spore.json splits.spore.json starting_soon.spore.json
        steam_achievements.spore.json stream_ending.spore.json subcounter.spore.json
    """,
    "templates": """
        activity_feed.html ads_dock.html alerts.html archipelago.html be_right_back.html bitbar.html
        bitboss.html bitcounter.html chat.html counter.html factorio.html ff7.html giveaway.html hype_cup.html
        pausedalerts.html poll.html predictions.html queue_dock.html roulette.html source_controls.html
        splits.html spotify.html starting_soon.html steam_achievements.html stream_ending.html
        stream_health.html subbar.html subcounter.html title.html trophies.html
    """,
    "templates/template_configs": """
        activity_feed.json ads_dock.json alerts.json archipelago.json be_right_back.json bitbar.json
        bitboss.json bitcounter.json chat.json counter.json factorio.json ff7.json giveaway.json hype_cup.json
        pausedalerts.json poll.json predictions.json queue_dock.json roulette.json source_controls.json
        splits.json spotify.json starting_soon.json steam_achievements.json stream_ending.json
        stream_health.json subbar.json subcounter.json title.json trophies.json
    """,
}


def shipped_files() -> Set[str]:
    return {f"{folder}/{name}".replace("%20", " ") for folder, names in SHIPPED.items() for name in names.split()}
