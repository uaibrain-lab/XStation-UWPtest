// SPDX-License-Identifier: GPL-2.0-or-later
#pragma once
#include <cstdint>
// Do not replay commands issued before controller replacement or focus loss.
struct DetroitRumbleGate {
    // Not 'small': rpcndr.h (pulled in by the Windows SDK) defines it as a macro for char.
    struct Output { bool apply; uint8_t small_motor,large_motor; };
    uint32_t seen=0;
    bool active=false;
    Output update(uint32_t command,bool allowed,bool changed) noexcept {
        if(!allowed||changed){
            bool stop=active||changed;
            active=false;seen=command;
            return {stop,0,0};
        }
        if(command==seen)return {false,0,0};
        seen=command;
        const uint8_t small_motor=static_cast<uint8_t>(command),large_motor=static_cast<uint8_t>(command>>8);
        active=small_motor||large_motor;
        return {true,small_motor,large_motor};
    }
};
