"""ИК медиа-устройства (ТВ, ресиверы): media_player поверх ИК-бластеров ZG-IR01."""
from __future__ import annotations

import logging

from homeassistant.components.media_player import (
    MediaPlayerDeviceClass,
    MediaPlayerEntity,
    MediaPlayerEntityFeature,
    MediaPlayerState,
)
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.util import slugify

from . import device_info, entry_area_id, load_code
from .helpers import assign_area, send_ir

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(hass, entry, async_add_entities):
    if entry.data.get("code_type") != "media_player":
        return
    code = await hass.async_add_executor_job(
        load_code, hass, "media_player", entry.data["code_id"]
    )
    if code is None:
        return
    async_add_entities([IRMediaPlayer(hass, entry, code)])


class IRMediaPlayer(MediaPlayerEntity, RestoreEntity):
    _attr_should_poll = False

    def __init__(self, hass, entry, code):
        self.hass = hass
        self._entry = entry
        self._code = code
        self._attr_has_entity_name = True
        self._attr_name = None
        self._attr_device_info = device_info(entry, code)
        self._attr_unique_id = f"ir_remote_manager_{entry.entry_id}"
        self.entity_id = f"media_player.{slugify(entry.data.get('name') or entry.title)}"
        self._attr_device_class = MediaPlayerDeviceClass.TV
        cmds = code.get("commands") or {}
        self._cmds = cmds
        feats = MediaPlayerEntityFeature.TURN_ON | MediaPlayerEntityFeature.TURN_OFF
        if "volumeUp" in cmds or "volumeDown" in cmds:
            feats |= MediaPlayerEntityFeature.VOLUME_STEP
        if "mute" in cmds:
            feats |= MediaPlayerEntityFeature.VOLUME_MUTE
        if "nextChannel" in cmds or "previousChannel" in cmds:
            feats |= MediaPlayerEntityFeature.NEXT_TRACK | MediaPlayerEntityFeature.PREVIOUS_TRACK
        srcs = cmds.get("sources")
        self._sources = srcs if isinstance(srcs, dict) else None
        if self._sources:
            feats |= MediaPlayerEntityFeature.SELECT_SOURCE
            self._attr_source_list = list(self._sources.keys())
        self._attr_supported_features = feats
        self._attr_state = MediaPlayerState.OFF
        self._attr_is_volume_muted = False
        self._attr_source = None

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        assign_area(self.hass, self.entity_id, entry_area_id(self.hass, self._entry))
        last = await self.async_get_last_state()
        if last is not None:
            try:
                self._attr_state = MediaPlayerState(last.state)
            except ValueError:
                pass

    def _send(self, key: str):
        payload = self._cmds.get(key)
        if isinstance(payload, str):
            send_ir(self.hass, self._entry.data["blaster"], payload)

    async def async_turn_on(self):
        self._attr_state = MediaPlayerState.ON
        self._send("on")
        self.async_write_ha_state()

    async def async_turn_off(self):
        self._attr_state = MediaPlayerState.OFF
        self._send("off")
        self.async_write_ha_state()

    async def async_volume_up(self):
        self._send("volumeUp")

    async def async_volume_down(self):
        self._send("volumeDown")

    async def async_mute_volume(self, mute: bool):
        self._attr_is_volume_muted = mute
        self._send("mute")
        self.async_write_ha_state()

    async def async_media_next_track(self):
        self._send("nextChannel")

    async def async_media_previous_track(self):
        self._send("previousChannel")

    async def async_select_source(self, source: str):
        if self._sources and source in self._sources:
            payload = self._sources[source]
            if isinstance(payload, str):
                send_ir(self.hass, self._entry.data["blaster"], payload)
            self._attr_source = source
            self.async_write_ha_state()
