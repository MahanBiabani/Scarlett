import React, { useState, useEffect } from "react";
import { Chessboard } from "react-chessboard";
import { Chess } from "chess.js";
import { X, Gamepad2 } from "lucide-react";

const ChessWindow = ({
    socket,
    position,
    onClose,
    activeDragElement,
    onMouseDown,
    zIndex = 40,
    data = {}
}) => {
    const [game, setGame] = useState(new Chess());
    const [fen, setFen] = useState("start");
    const [optionSquares, setOptionSquares] = useState({});

    const theme = data.theme || { dark: "#6e4b46", light: "#e8d8cb", glow: "none" };

    useEffect(() => {
        if (!socket) return;

        const handlePluginUpdate = (updateData) => {
            if (updateData.plugin === "chess" && updateData.data?.fen) {
                setFen(updateData.data.fen);
                setGame(new Chess(updateData.data.fen));
            }
        };

        socket.on("plugin_update", handlePluginUpdate);
        socket.emit("plugin_action", {
            plugin: "chess",
            action: "chess_state_request",
            payload: {}
        });

        return () => {
            socket.off("plugin_update", handlePluginUpdate);
        };
    }, [socket]);

    const onDrop = (sourceSquare, targetSquare, piece) => {
        setOptionSquares({});
        try {
            const move = game.move({
                from: sourceSquare,
                to: targetSquare,
                promotion: piece[1].toLowerCase() === "p" ? "q" : undefined,
            });

            if (move === null) return false;

            setFen(game.fen());
            socket.emit("plugin_action", {
                plugin: "chess",
                action: "chess_user_move",
                payload: { move: move.from + move.to + (move.promotion || '') }
            });
            return true;
        } catch (e) {
            return false;
        }
    };

    const getMoveOptions = (square) => {
        const moves = game.moves({ square, verbose: true });
        if (moves.length === 0) {
            setOptionSquares({});
            return;
        }
        const newSquares = {};
        moves.map((move) => {
            newSquares[move.to] = {
                background: theme.glow !== "none" ? `${theme.glow}44` : 'rgba(240, 88, 79, 0.45)',
                borderRadius: '50%',
            };
            return move;
        });
        setOptionSquares(newSquares);
    };

    const pieceFilter = theme.glow && theme.glow !== "none" ? `drop-shadow(0 0 5px ${theme.glow}) drop-shadow(0 0 8px ${theme.glow})` : 'none';

    return (
        <div
            id="chess"
            className={`win${activeDragElement === "chess" ? " is-dragging" : ""}`}
            style={{
                left: position?.x || window.innerWidth / 2,
                top: position?.y || window.innerHeight / 2,
                transform: "translate(-50%, -50%)",
                width: 400,
                pointerEvents: 'auto',
                zIndex: zIndex
            }}
        >
            <div
                data-drag-handle
                onMouseDown={(e) => onMouseDown && onMouseDown(e, 'chess')}
                className="win-head"
            >
                <span className="win-title">
                    <Gamepad2 size={14} />
                    Chess
                </span>
                <button onClick={onClose} className="icon-btn" aria-label="Close">
                    <X size={16} />
                </button>
            </div>

            <div className="chess-board">
                <Chessboard
                    position={fen}
                    onPieceDrop={onDrop}
                    onSquareClick={getMoveOptions}
                    customSquareStyles={{ ...optionSquares }}
                    boardOrientation="white"
                    customDarkSquareStyle={{ backgroundColor: theme.dark, transition: 'background-color 0.5s' }}
                    customLightSquareStyle={{ backgroundColor: theme.light, transition: 'background-color 0.5s' }}
                    customPieces={(piece) => (
                        <div
                            style={{
                                width: '100%',
                                height: '100%',
                                display: 'flex',
                                justifyContent: 'center',
                                alignItems: 'center',
                                fontSize: '40px',
                                filter: pieceFilter,
                                transition: 'filter 0.5s'
                            }}
                        >
                            {piece === 'wP' && '♙'}
                            {piece === 'wN' && '♘'}
                            {piece === 'wB' && '♗'}
                            {piece === 'wR' && '♖'}
                            {piece === 'wQ' && '♕'}
                            {piece === 'wK' && '♔'}
                            {piece === 'bP' && '♟'}
                            {piece === 'bN' && '♞'}
                            {piece === 'bB' && '♝'}
                            {piece === 'bR' && '♜'}
                            {piece === 'bQ' && '♛'}
                            {piece === 'bK' && '♚'}
                        </div>
                    )}
                />
            </div>
        </div>
    );
};

ChessWindow.pluginMeta = {
    label: "Chess Match",
    icon: Gamepad2,
};

export default ChessWindow;
